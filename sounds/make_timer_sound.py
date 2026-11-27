"""Generate sounds/timer.wav: a phone-style "timer expired" beep pattern.

Four quick, bright beeps and a short pause (one loop, ~1.3 s). The board
plays it over and over until you stop the alarm.

    python3 sounds/make_timer_sound.py
"""

import math
import struct
import wave
from pathlib import Path

RATE = 44100
FREQ = 2093.0          # C7: high and piercing like a phone timer
BEEP = 0.085           # seconds per beep
GAP = 0.065            # silence between beeps
BEEPS = 4
TAIL = 0.65            # silence after the group
VOLUME = 0.55
FADE = 0.004           # short fade so the beeps don't click

OUT = Path(__file__).resolve().parent / "timer.wav"


def beep():
    n = int(RATE * BEEP)
    fade = int(RATE * FADE)
    samples = []
    for i in range(n):
        t = i / RATE
        # fundamental plus a little 2nd/3rd harmonic for a buzzy, "digital" edge
        s = (math.sin(2 * math.pi * FREQ * t)
             + 0.30 * math.sin(2 * math.pi * 2 * FREQ * t)
             + 0.15 * math.sin(2 * math.pi * 3 * FREQ * t)) / 1.45
        env = min(1.0, i / fade, (n - 1 - i) / fade)
        samples.append(s * env * VOLUME)
    return samples


def silence(seconds):
    return [0.0] * int(RATE * seconds)


def main():
    pattern = []
    for k in range(BEEPS):
        pattern += beep()
        pattern += silence(GAP if k < BEEPS - 1 else TAIL)
    with wave.open(str(OUT), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(s * 32767)) for s in pattern))
    print(f"wrote {OUT} ({len(pattern) / RATE:.2f} s)")


if __name__ == "__main__":
    main()
