#!/usr/bin/python3
# maple-no-suspend: keep Ubuntu Touch awake during bring-up (USB network, live logs).
# repowerd suspends through libsuspend's "legacy" backend (writes /sys/power/state itself), so
# systemd target masks and logind inhibitors do not stop it. Hold a repowerd system-state request
# (state 1 = active) instead; repowerd drops it if this process goes away, so (re)acquire it
# whenever repowerd (re)appears on the bus.
from gi.repository import Gio, GLib

bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)

def acquire(*_):
    try:
        r = bus.call_sync("com.lomiri.Repowerd", "/com/lomiri/Repowerd", "com.lomiri.Repowerd",
                          "requestSysState", GLib.Variant("(si)", ("maple-no-suspend", 1)),
                          GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 5000, None)
        print("holding repowerd sys state, cookie", r.unpack()[0], flush=True)
    except GLib.Error as e:
        print("requestSysState failed:", e.message, flush=True)

Gio.bus_watch_name_on_connection(bus, "com.lomiri.Repowerd", Gio.BusNameWatcherFlags.NONE,
                                 acquire, None)
GLib.MainLoop().run()
