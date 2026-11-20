#!/usr/bin/python3
# Patch the UT camera app (ViewFinderView.qml + ViewFinderOverlay.qml) so a tap on the viewfinder is
# handed to maple-af: the normalised point goes into the app's own cache dir (allowed by its AppArmor
# profile), maple-af picks it up and focuses there. Usage: maple-tapfocus.py <qml/Viewfinder dir>
import sys
d = sys.argv[1]

f = d + "/ViewFinderView.qml"; s = open(f).read()
if "maple: tap-to-focus" not in s:
    imp = "import QtMultimedia"
    i = s.index(imp)
    s = s[:i] + "import Qt.labs.settings 1.0\n" + s[i:]
    old = """                focus.customFocusPoint = normalizedPoint;
                focus.focusPointMode = Camera.FocusPointCustom;
"""
    new = old + """                // maple: tap-to-focus, handed to maple-af through the app cache dir
                mapleFocus.point = normalizedPoint.x.toFixed(4) + " " + normalizedPoint.y.toFixed(4) + " " + Date.now();
"""
    assert old in s
    s = s.replace(old, new, 1)
    old = """        function autoFocus() {"""
    new = """        property var mapleFocus: Settings {
            fileName: "/home/phablet/.cache/camera.ubports/maple-focus.ini"
            property string point: ""
        }

""" + old
    assert old in s
    s = s.replace(old, new, 1)
    open(f, "w").write(s)

f = d + "/ViewFinderOverlay.qml"; s = open(f).read()
old = """                enabled: camera.focus.isFocusPointModeSupported(Camera.FocusPointCustom) &&
                         !camera.photoCaptureInProgress"""
new = """                enabled: /* maple: tap-to-focus via maple-af */
                         !camera.photoCaptureInProgress"""
if old in s:
    s = s.replace(old, new, 1)
    open(f, "w").write(s)
print("patched")
