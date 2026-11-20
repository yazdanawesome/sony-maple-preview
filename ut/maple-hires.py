#!/usr/bin/python3
# Patch the UT camera app: after a rear-camera photo (/dev/video50) is saved, ask maple-af for a
# full-resolution (2528x1896 RAW, developed on the CPU) capture that replaces the saved 1280x960 file (maple-still --replace
# keeps the app's EXIF). The request goes through the maple-focus.ini Settings object (see
# maple-tapfocus.py) as "still=<path>|<ms>". Skipped with flash On (maple-af also skips it when Auto fired the LED: the light is off by then)
# and with date stamps (they are drawn into the small image). The viewfinder pauses ~2 s; the file is replaced ~30 s later.
# Usage: maple-hires.py <qml/Viewfinder dir>   (idempotent; run after maple-tapfocus.py)
import sys
d = sys.argv[1]
f = d + "/ViewFinderView.qml"; s = open(f).read()
if "property string still" not in s:
    old = '''            property string point: ""
'''
    assert old in s, "run maple-tapfocus.py first"
    s = s.replace(old, old + '''            property string still: ""
''', 1)
if "maple: hires" not in s:
    old = '''            onImageSaved: {
'''
    assert old in s
    s = s.replace(old, old + '''                // maple: hires - replace the rear photo by a full-resolution capture (maple-still)
                if (camera.deviceId === "/dev/video50" && !main.contentExportMode &&
                        viewFinderOverlay.settings.flashMode !== Camera.FlashOn &&
                        !viewFinderOverlay.settings.dateStampImages)
                    camera.mapleFocus.still = path + "|" + Date.now();
''', 1)
open(f, "w").write(s)
print("patched")
