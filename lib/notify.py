import threading
import time
import subprocess
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
SOUND_DIR = BASE_DIR / "sounds"

DEFAULT_SOUND = SOUND_DIR / "alarm.oga"


def send_notification(
    title,
    message="",
    urgency="normal",
    timeout=2000,
    sound=True
):
    """
    Send desktop notification using notify-send.

    urgency:
        low
        normal
        critical

    timeout:
        milliseconds
    """

    cmd = [
        "notify-send",
        "-a", "Dayflow",
        "-u",
        urgency,
        "-t", str(timeout),
        "-p",
    ]
    if not sound:
        cmd += ["-h", "boolean:suppress-sound:true"]
    cmd += [title, message]

    result = subprocess.run(cmd, capture_output=True, text=True)
    notif_id = result.stdout.strip()

    # GNOME ignores -t, so force-close after the timeout via dbus
    if notif_id.isdigit():
        close_delay = max(timeout // 1000, 1)
        subprocess.Popen(
            ["bash", "-c",
             f"sleep {close_delay} && "
             f"gdbus call --session "
             f"--dest org.freedesktop.Notifications "
             f"--object-path /org/freedesktop/Notifications "
             f"--method org.freedesktop.Notifications.CloseNotification "
             f"{notif_id} >/dev/null 2>&1"]
        )


def play_sound(sound_file=None):
    """
    Play notification sound using paplay.
    A tiny delay prevents the start of the sound from getting clipped.
    """

    if sound_file is None:
        sound_file = DEFAULT_SOUND

    sound_file = str(sound_file)

    time.sleep(0.15)

    cmd = [
        "paplay",
        sound_file
    ]

    subprocess.run(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )


def alert(
    title,
    message="",
    urgency="critical",
    sound=True
):
    """
    Combined notification + sound.
    """

    send_notification(
        title=title,
        message=message,
        urgency=urgency,
        sound=sound
    )

    if sound:
        play_sound()


def fullscreen_alert(message):
    """
    Interruptive fullscreen popup using zenity.
    """

    cmd = [
        "zenity",
        "--warning",
        "--title=Dayflow",
        f"--text={message}",
        "--width=400",
        "--height=200"
    ]

    subprocess.run(cmd)


def voice_alert(message):
    """
    Text-to-speech alert.
    Requires:
        sudo apt install speech-dispatcher
    """

    cmd = [
        "spd-say",
        message
    ]

    subprocess.run(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )


TIMER_SOUND = SOUND_DIR / "timer.wav"


class Alarm:
    """A sound that repeats until stop() is called.

    Plays sounds/timer.wav (falling back to alarm.oga) back to back in a
    background thread. start() while already ringing does nothing.
    """

    def __init__(self, sound_file=None):
        self.sound_file = Path(sound_file) if sound_file else (
            TIMER_SOUND if TIMER_SOUND.exists() else DEFAULT_SOUND)
        self._stop = threading.Event()
        self._thread = None
        self._proc = None
        self._lock = threading.Lock()

    @property
    def ringing(self):
        return (self._thread is not None and self._thread.is_alive()
                and not self._stop.is_set())

    def start(self):
        if self.ringing:
            return
        if self._thread is not None:
            self._thread.join(2)  # let a just-stopped loop finish
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        with self._lock:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()

    def _loop(self):
        while not self._stop.is_set():
            with self._lock:
                if self._stop.is_set():
                    break
                try:
                    self._proc = subprocess.Popen(
                        ["paplay", str(self.sound_file)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL)
                except OSError:
                    return  # no paplay: nothing we can do
            self._proc.wait()
            if self._proc.returncode not in (0, -15):
                self._stop.wait(1.0)  # sound failed; don't spin
