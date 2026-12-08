"""Top-bar timer for the Dayflow Board.

Shows the running note's countdown and the first few words of its title in
the GNOME top bar, e.g.  "▶ 12:34  Results 4.1 prose…", with a small menu
(show the board, pause/resume, +5 min, reset, done, stop the alarm).

It speaks the StatusNotifierItem ("AppIndicator") protocol over D-Bus
directly, so it needs no extra packages: Ubuntu's AppIndicator extension
(ubuntu-appindicators@ubuntu.com, on by default) draws it. Without that
extension, or any other tray host, it quietly does nothing.
"""

import os

from gi.repository import Gio, GLib

ITEM_PATH = "/StatusNotifierItem"
MENU_PATH = "/MenuBar"
WATCHER = "org.kde.StatusNotifierWatcher"
WATCHER_PATH = "/StatusNotifierWatcher"

TITLE_WORDS = 4      # words of the title shown next to the clock
TITLE_CHARS = 26     # and at most this many characters

ITEM_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="XAyatanaLabel" type="s" access="read"/>
    <property name="XAyatanaLabelGuide" type="s" access="read"/>
    <property name="XAyatanaOrderingIndex" type="u" access="read"/>
    <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
    <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
    <method name="ProvideXdgActivationToken"><arg type="s" direction="in"/></method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewToolTip"/>
    <signal name="NewStatus"><arg type="s"/></signal>
    <signal name="XAyatanaNewLabel"><arg type="s"/><arg type="s"/></signal>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
      <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" direction="in"/><arg type="as" direction="in"/>
      <arg type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" direction="in"/><arg type="s" direction="in"/>
      <arg type="v" direction="in"/><arg type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/>
    </method>
    <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
    <method name="AboutToShowGroup">
      <arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/>
    </method>
    <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
    <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
  </interface>
</node>
"""


def short_title(title, words=TITLE_WORDS, chars=TITLE_CHARS):
    """First few words of a title, ellipsised: 'Results 4.1 prose: plume…'."""
    parts = title.split()
    text = " ".join(parts[:words])
    cut = len(parts) > words
    if len(text) > chars:
        text, cut = text[:chars].rstrip(), True
    return text + ("…" if cut else "")


class TopBarTimer:
    """A StatusNotifierItem showing a text label, with a menu.

    ``actions`` maps menu keys ('show', 'toggle', 'extend', 'reset', 'done',
    'stop-alarm') to callables. Call ``update(label, menu_state)`` as often
    as you like; D-Bus signals go out only when something changed.
    """

    def __init__(self, connection, actions, app_id="dayflow"):
        self.conn = connection
        self.actions = actions
        self.app_id = app_id
        self.label = ""
        self.status = "Passive"   # hidden until a note is in Doing
        self.token = None         # xdg-activation token from the shell
        self.revision = 1
        self.menu = {}            # id -> properties
        self._menu_state = None
        self._ids = []
        self._registered = False
        self.bus_name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"
        self._set_menu(("Start next", True, False, False))

        item = Gio.DBusNodeInfo.new_for_xml(ITEM_XML).interfaces[0]
        menu = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        self._ids.append(self.conn.register_object(
            ITEM_PATH, item, self._item_call, self._item_get, None))
        self._ids.append(self.conn.register_object(
            MENU_PATH, menu, self._menu_call, self._menu_get, None))
        self._own = Gio.bus_own_name_on_connection(
            self.conn, self.bus_name, Gio.BusNameOwnerFlags.NONE, None, None)
        # Register now, and again whenever the shell (the watcher) restarts.
        self._watch = Gio.bus_watch_name_on_connection(
            self.conn, WATCHER, Gio.BusNameWatcherFlags.NONE,
            lambda *_: self._register(), None)

    # ----- public --------------------------------------------------------

    def update(self, label, menu_state):
        """label: text for the top bar, or None to hide the item.
        menu_state: (toggle label, toggle enabled, has note, alarm ringing)."""
        status = "Active" if label else "Passive"
        if status != self.status:
            self.status = status
            self._emit_item("NewStatus", GLib.Variant("(s)", (status,)))
        if label and label != self.label:
            self.label = label
            self._emit_item("XAyatanaNewLabel", GLib.Variant("(ss)", (label, "")))
            self._emit_item("NewToolTip", None)
        if menu_state != self._menu_state:
            self._set_menu(menu_state)
            self.revision += 1
            self._emit(MENU_PATH, "com.canonical.dbusmenu", "LayoutUpdated",
                       GLib.Variant("(ui)", (self.revision, 0)))

    def close(self):
        for i in self._ids:
            self.conn.unregister_object(i)
        Gio.bus_unwatch_name(self._watch)
        Gio.bus_unown_name(self._own)

    # ----- StatusNotifierItem -------------------------------------------

    def _register(self):
        self.conn.call(WATCHER, WATCHER_PATH, WATCHER, "RegisterStatusNotifierItem",
                       GLib.Variant("(s)", (self.bus_name,)), None,
                       Gio.DBusCallFlags.NONE, 2000, None, None)

    def _emit(self, path, iface, name, params):
        try:
            self.conn.emit_signal(None, path, iface, name, params)
        except GLib.Error:
            pass

    def _emit_item(self, name, params):
        self._emit(ITEM_PATH, "org.kde.StatusNotifierItem", name, params)

    def _item_get(self, conn, sender, path, iface, prop):
        values = {
            "Category": ("s", "ApplicationStatus"),
            "Id": ("s", self.app_id),
            "Title": ("s", "Dayflow"),
            "Status": ("s", self.status),
            "WindowId": ("i", 0),
            "IconName": ("s", "alarm-symbolic"),
            "IconThemePath": ("s", ""),
            "OverlayIconName": ("s", ""),
            "AttentionIconName": ("s", ""),
            "ToolTip": ("(sa(iiay)ss)", ("", [], "Dayflow", self.label)),
            "ItemIsMenu": ("b", False),
            "Menu": ("o", MENU_PATH),
            "XAyatanaLabel": ("s", self.label),
            "XAyatanaLabelGuide": ("s", ""),
            "XAyatanaOrderingIndex": ("u", 0),
        }
        if prop not in values:
            return None
        return GLib.Variant(*values[prop])

    def _item_call(self, conn, sender, path, iface, method, params, invocation):
        if method == "ProvideXdgActivationToken":
            self.token = params.unpack()[0]
        elif method in ("Activate", "SecondaryActivate"):
            GLib.idle_add(self._run, "show")
        invocation.return_value(None)

    # ----- menu (com.canonical.dbusmenu) ---------------------------------

    def _set_menu(self, state):
        toggle_label, toggle_on, has_note, ringing = state
        self._menu_state = state
        self.menu = {
            0: {"children-display": GLib.Variant("s", "submenu")},
            1: {"label": GLib.Variant("s", "Show board")},
            2: {"type": GLib.Variant("s", "separator")},
            3: {"label": GLib.Variant("s", toggle_label),
                "enabled": GLib.Variant("b", toggle_on)},
            4: {"label": GLib.Variant("s", "+5 min"),
                "visible": GLib.Variant("b", has_note)},
            5: {"label": GLib.Variant("s", "Reset timer"),
                "visible": GLib.Variant("b", has_note)},
            6: {"label": GLib.Variant("s", "Done"),
                "visible": GLib.Variant("b", has_note)},
            7: {"label": GLib.Variant("s", "Stop alarm"),
                "visible": GLib.Variant("b", ringing)},
        }

    MENU_KEYS = {1: "show", 3: "toggle", 4: "extend", 5: "reset", 6: "done",
                 7: "stop-alarm"}

    def _layout(self, item_id):
        children = [] if item_id else [
            GLib.Variant("(ia{sv}av)", (i, self.menu[i], [])) for i in range(1, 8)]
        return (item_id, self.menu.get(item_id, {}), children)

    def _menu_get(self, conn, sender, path, iface, prop):
        return {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        }.get(prop)

    def _menu_call(self, conn, sender, path, iface, method, params, invocation):
        args = params.unpack()
        if method == "GetLayout":
            invocation.return_value(GLib.Variant(
                "(u(ia{sv}av))", (self.revision, self._layout(args[0]))))
        elif method == "GetGroupProperties":
            ids = args[0] or list(self.menu)
            invocation.return_value(GLib.Variant(
                "(a(ia{sv}))", ([(i, self.menu[i]) for i in ids if i in self.menu],)))
        elif method == "GetProperty":
            value = self.menu.get(args[0], {}).get(args[1], GLib.Variant("s", ""))
            invocation.return_value(GLib.Variant("(v)", (value,)))
        elif method == "Event":
            if args[1] == "clicked":
                self._clicked(args[0])
            invocation.return_value(None)
        elif method == "EventGroup":
            for item_id, event, _data, _ts in args[0]:
                if event == "clicked":
                    self._clicked(item_id)
            invocation.return_value(GLib.Variant("(ai)", ([],)))
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_value(None)

    def _clicked(self, item_id):
        key = self.MENU_KEYS.get(item_id)
        if key:
            GLib.idle_add(self._run, key)

    def _run(self, key):
        fn = self.actions.get(key)
        if fn:
            if key == "show":
                fn(self.token)
                self.token = None
            else:
                fn()
        return False
