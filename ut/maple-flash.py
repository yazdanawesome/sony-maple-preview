#!/usr/bin/python3
# Patch the UT camera app for flash photos on the rear relay camera (/dev/video50).
# The v4l2 backend reports no flash (camera.advanced.hasFlash false), and the confined app cannot
# drive the LED anyway. So: the flash option is offered for video50; with flash On/Auto, shoot()
# first writes a request ("on"/"auto" + timestamp) through the maple-focus.ini Settings object
# (see maple-tapfocus.py), waits 1.4 s (Settings write delay ~0.5 s + auto-exposure adapting to the
# light) and then shoots; after the capture it writes "off". maple-af (root) drives white:flash.
# Usage: maple-flash.py <qml/Viewfinder dir>   (idempotent; run after maple-tapfocus.py)
import sys
d = sys.argv[1]

f = d + "/ViewFinderView.qml"; s = open(f).read()
if "property string flash" not in s:
    old = '''            property string point: ""
'''
    assert old in s, "run maple-tapfocus.py first"
    s = s.replace(old, old + '''            property string flash: ""
''', 1)
    open(f, "w").write(s)

f = d + "/ViewFinderOverlay.qml"; s = open(f).read()
if "maple: flash" not in s:
    # 1. offer the still-photo flash option for the rear relay camera (first occurrence = stills model)
    old = "                    property bool available: camera.advanced.hasFlash\n"
    assert old in s
    s = s.replace(old, '                    property bool available: camera.advanced.hasFlash || camera.deviceId === "/dev/video50" // maple: flash\n', 1)
    # 2. shoot(): ask maple-af for light first, shoot when it has settled
    old = '''        function shoot() {
'''
    new = '''        // maple: flash for the rear relay camera, lit by maple-af (the LED needs root)
        Timer {
            id: mapleFlashTimer
            property bool armed: false
            interval: 1400
            onTriggered: { armed = true; controls.shoot(); }
        }

        function shoot() {
            if (camera.deviceId === "/dev/video50" && camera.captureMode == Camera.CaptureStillImage &&
                    settings.flashMode !== Camera.FlashOff && !mapleFlashTimer.armed) {
                if (!mapleFlashTimer.running) {
                    camera.mapleFocus.flash = (settings.flashMode === Camera.FlashOn ? "on " : "auto ") + Date.now();
                    mapleFlashTimer.start();
                }
                return;
            }
            mapleFlashTimer.armed = false;
'''
    assert old in s
    s = s.replace(old, new, 1)
    # 3. lights off once the picture is taken
    old = '''        target: camera.imageCapture
        onImageCaptured: {
'''
    new = old + '''           if (camera.mapleFocus.flash.indexOf("off") !== 0) camera.mapleFocus.flash = "off " + Date.now(); // maple: flash
'''
    assert old in s
    s = s.replace(old, new, 1)
    open(f, "w").write(s)
print("patched")
