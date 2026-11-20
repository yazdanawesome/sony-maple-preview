#!/usr/bin/python3
"""GNSS from the msm8998 modem for gpsd (and so for lomiri-location-service).

The modem's QMI LOC service (reached over QRTR, no SIM needed) produces NMEA.
This daemon owns one LOC client, registers for NMEA indications and writes them
to the master side of a pseudo terminal; /run/maple-gnss/nmea links to the slave
side, which gpsd uses as an ordinary NMEA receiver.

gpsd (started without -n) opens the device only while a client is watching.
A pty master reports POLLHUP while nobody has the slave open, so the GNSS session
runs only while gpsd has the device open, and the GNSS engine stays off otherwise.
"""
import os, select, sys, tty
import gi
gi.require_version("Qmi", "1.0")
gi.require_version("Qrtr", "1.0")
from gi.repository import GLib, Qmi, Qrtr

LINK_DIR = "/run/maple-gnss"
LINK = LINK_DIR + "/nmea"
MODEM_NODE = 0

loop = GLib.MainLoop()
state = {"client": None, "device": None, "running": False, "slave_open": False}


def log(*a):
    print(*a, flush=True)


def fail(msg):
    log(msg)
    loop.quit()
    sys.exit(1)


master, slave = os.openpty()
tty.setraw(slave)
slave_name = os.ttyname(slave)
os.close(slave)
poller = select.poll()
poller.register(master, select.POLLIN | select.POLLHUP)
os.makedirs(LINK_DIR, exist_ok=True)
try:
    os.unlink(LINK)
except FileNotFoundError:
    pass
os.symlink(slave_name, LINK)
os.chmod(slave_name, 0o660)
try:
    import grp
    os.chown(slave_name, 0, grp.getgrnam("dialout").gr_gid)  # gpsd drops to user gpsd (group dialout)
except (KeyError, OSError):
    pass
log("NMEA device", LINK, "->", slave_name)


def on_nmea(client, output):
    s = output.get_nmea_string()
    if s and state["slave_open"]:
        line = s.strip() + "\r\n"
        try:
            os.write(master, line.encode("ascii", "replace"))
        except OSError:
            pass


def loc_start():
    if state["running"] or not state["client"]:
        return
    inp = Qmi.MessageLocStartInput.new()
    inp.set_session_id(0)
    inp.set_fix_recurrence_type(Qmi.LocFixRecurrenceType.PERIODIC_FIXES)
    inp.set_minimum_interval_between_position_reports(1000)
    inp.set_intermediate_report_state(Qmi.LocIntermediateReportState.DISABLE)
    state["client"].start(inp, 10, None, lambda c, r: (c.start_finish(r), log("GNSS session started")))
    state["running"] = True


def loc_stop():
    if not state["running"] or not state["client"]:
        return
    inp = Qmi.MessageLocStopInput.new()
    inp.set_session_id(0)
    state["client"].stop(inp, 10, None, lambda c, r: (c.stop_finish(r), log("GNSS session stopped")))
    state["running"] = False


def check_master():
    # POLLHUP on the master side: nobody has the slave open
    ev = dict(poller.poll(0)).get(master, 0)
    hup = bool(ev & select.POLLHUP)
    if ev & select.POLLIN and not hup:
        try:
            os.read(master, 4096)  # gpsd may write probe strings; ignore
        except OSError:
            pass
    if state["slave_open"] == hup:
        state["slave_open"] = not hup
        log("NMEA device", "opened" if not hup else "closed")
        loc_start() if not hup else loc_stop()
    return True


def rewatch():
    GLib.timeout_add(500, check_master)


def client_ready(device, res):
    client = device.allocate_client_finish(res)
    state["client"] = client
    client.connect("nmea", on_nmea)
    inp = Qmi.MessageLocRegisterEventsInput.new()
    inp.set_event_registration_mask(Qmi.LocEventRegistrationFlag.NMEA)
    client.register_events(inp, 10, None, lambda c, r: c.register_events_finish(r))
    log("LOC client ready")
    rewatch()


def device_open(device, res):
    device.open_finish(res)
    device.allocate_client(Qmi.Service.LOC, Qmi.CID_NONE, 10, None, client_ready)


def device_ready(_src, res):
    device = Qmi.Device.new_from_node_finish(res)
    state["device"] = device
    device.open(Qmi.DeviceOpenFlags.NONE, 15, None, device_open)


def node_ready(bus, res):
    node = bus.wait_for_node_finish(res)
    Qmi.Device.new_from_node(node, None, device_ready)


def bus_ready(_src, res):
    bus = Qrtr.Bus.new_finish(res)
    state["bus"] = bus
    bus.wait_for_node(MODEM_NODE, 120000, None, node_ready)


Qrtr.Bus.new(1000, None, bus_ready)
loop.run()
