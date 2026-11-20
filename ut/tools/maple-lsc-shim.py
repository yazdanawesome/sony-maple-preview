#!/usr/bin/python3
"""Stand-in for the D-Bus side of lomiri-system-compositor.

Lomiri runs directly on KMS here (nested Mir 1 under lomiri-system-compositor only
showed the first frames on msm), but repowerd still talks to the system compositor:
  - com.lomiri.SystemCompositor.Display      TurnOn/TurnOff(s), ActiveOutputs (ii)
  - com.lomiri.SystemCompositor.PowerButton  signals Press / Release
  - com.lomiri.SystemCompositor.UserActivity signal Activity(i): 0 changes the power
    state (wakes the screen), 1 only extends it
Without these the power key does nothing and the screen never blanks on inactivity.
repowerd sets the backlight brightness itself; TurnOn/TurnOff here also toggle bl_power.
"""
import glob, os, struct, sys, time
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

BL = (glob.glob("/sys/class/backlight/*") or [None])[0]
XML = """<node><interface name='com.lomiri.SystemCompositor.Display'>
  <method name='TurnOn'><arg type='s' name='what' direction='in'/></method>
  <method name='TurnOff'><arg type='s' name='what' direction='in'/></method>
  <property name='ActiveOutputs' type='(ii)' access='read'/>
</interface></node>"""
EV = struct.Struct("llHHi")
EV_KEY, EV_ABS, KEY_POWER, BTN_TOUCH = 1, 3, 116, 330

bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
state = {"on": True, "last_activity": 0.0}


def log(*a):
    print(*a, flush=True)


def set_blank(off):
    if BL:
        try:
            with open(BL + "/bl_power", "w") as f:
                f.write("4" if off else "0")
        except OSError as e:
            log("bl_power:", e)


def on_call(conn, sender, path, iface, method, params, inv):
    if method in ("TurnOn", "TurnOff"):
        on = method == "TurnOn"
        log(method, params.unpack()[0])
        if on != state["on"]:
            state["on"] = on
            set_blank(not on)
        inv.return_value(None)
    else:
        inv.return_dbus_error("org.freedesktop.DBus.Error.UnknownMethod", method)


def on_get(conn, sender, path, iface, prop):
    if prop == "ActiveOutputs":
        return GLib.Variant("(ii)", (1, 0))
    return None


info = Gio.DBusNodeInfo.new_for_xml(XML)
bus.register_object("/com/lomiri/SystemCompositor/Display", info.interfaces[0], on_call, on_get, None)
for name in ("Display", "PowerButton", "UserActivity"):
    Gio.bus_own_name_on_connection(bus, "com.lomiri.SystemCompositor." + name,
                                   Gio.BusNameOwnerFlags.NONE, None, None)


def emit(name, signal, args):
    bus.emit_signal(None, "/com/lomiri/SystemCompositor/" + name,
                    "com.lomiri.SystemCompositor." + name, signal, args)


def activity(kind):
    # touches only extend the power state; rate-limit to one signal per second
    now = time.monotonic()
    if kind == 1 and now - state["last_activity"] < 1.0:
        return
    state["last_activity"] = now
    emit("UserActivity", "Activity", GLib.Variant("(i)", (kind,)))


def device_name(path):
    try:
        with open("/sys/class/input/%s/device/name" % os.path.basename(path)) as f:
            return f.read().strip()
    except OSError:
        return ""


def watch(path, kind):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)

    def ready(source, cond):
        try:
            data = os.read(fd, EV.size * 64)
        except BlockingIOError:
            return True
        except OSError:
            return False
        for i in range(0, len(data) - EV.size + 1, EV.size):
            _, _, t, code, value = EV.unpack_from(data, i)
            if kind == "power" and t == EV_KEY and code == KEY_POWER and value in (0, 1):
                emit("PowerButton", "Press" if value else "Release", None)
            elif kind == "touch" and t == EV_KEY and code == BTN_TOUCH and value == 1:
                activity(1)
            elif kind == "keys" and t == EV_KEY and value == 1:
                activity(0)
        return True

    GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_ERR | GLib.IO_HUP, ready)


for dev in sorted(glob.glob("/dev/input/event*")):
    n = device_name(dev)
    kind = {"pm8941_pwrkey": "power", "Side buttons": "keys"}.get(n)
    if kind is None and "Synaptics" in n:
        kind = "touch"
    if kind:
        log("watching", dev, n, kind)
        watch(dev, kind)

set_blank(False)
GLib.MainLoop().run()
