#!/usr/bin/python3
# Patch the UT camera app (ViewFinderView.qml) so the relay cameras report their sensor mounting
# angle. v4l2loopback devices have no orientation (Qt gives 0), so v4l2-relayd used to rotate every
# frame on the CPU (videoflip: 30 -> 7 fps). With the angle known the app rotates the viewfinder in
# its scene graph (GPU, free) and writes the matching EXIF orientation, exactly as on Android devices.
#   rear  /dev/video50: unrotated; 270 (user-checked on the phone: 90 was upside down)
#   front /dev/video51: unrotated and unmirrored too, 270 again (the IMX258 sits the other way round
#     but the old relay transpose was upright+mirror, i.e. unmirrored upright = the same clockwise turn);
#     only the viewfinder is mirrored (selfie view), so saved photos are not (user: they were mirrored)
# Usage: maple-orient.py <qml/Viewfinder dir>   (idempotent, also upgrades an older patch)
import re, sys
f = sys.argv[1] + "/ViewFinderView.qml"; s = open(f).read()
PROP = ('        // maple: relay cameras are sent unrotated, the app turns them (see tools/maple-orient.py)\n'
        '        property int mapleOrientation: (deviceId === "/dev/video50" || deviceId === "/dev/video51") ? 270 : orientation\n')
if "mapleOrientation" not in s:
    old = "        property bool failedToConnect: false\n"
    assert old in s
    s = s.replace(old, old + PROP, 1)
    for old, new in (("                    return camera.orientation;\n",
                      "                    return camera.mapleOrientation;\n"),
                     ("        sensorOrientation: camera.orientation\n",
                      "        sensorOrientation: camera.mapleOrientation\n")):
        assert old in s, old
        s = s.replace(old, new)
else:
    s = re.sub(r"        // maple: rear IMX400 relay[^\n]*\n        property int mapleOrientation:[^\n]*\n"
               r"|        // maple: relay cameras are sent unrotated[^\n]*\n        property int mapleOrientation:[^\n]*\n",
               lambda m: PROP, s, count=1)
MIRROR_OLD = '''            transform: Rotation {
                origin.x: viewFinder.width / 2
                origin.y: viewFinder.height / 2
                axis.x: 0; axis.y: 1; axis.z: 0
                angle: application.desktopMode ? 180 : 0
            }
'''
MIRROR_NEW = '''            transform: [
                Rotation {
                    origin.x: viewFinder.width / 2
                    origin.y: viewFinder.height / 2
                    axis.x: 0; axis.y: 1; axis.z: 0
                    angle: application.desktopMode ? 180 : 0
                },
                // maple: selfie view for the front relay camera (frames and photos stay unmirrored)
                Scale {
                    origin.x: viewFinder.width / 2
                    xScale: camera.deviceId === "/dev/video51" ? -1 : 1
                }
            ]
'''
if "maple: selfie view" not in s:
    assert MIRROR_OLD in s
    s = s.replace(MIRROR_OLD, MIRROR_NEW, 1)
open(f, "w").write(s)
print("patched")
