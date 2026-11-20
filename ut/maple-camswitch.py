import sys
f = sys.argv[1]; s = open(f).read()
old = "                    camera.position = (camera.position === Camera.FrontFace) ? Camera.BackFace : Camera.FrontFace;\n"
new = """                    // maple: v4l2loopback cameras have no position; cycle the relay devices by deviceId
                    var cams = QtMultimedia.availableCameras.filter(function(c) { return c.deviceId.indexOf("/dev/video5") === 0; });
                    if (cams.length > 1) {
                        var cur = 0;
                        for (var k = 0; k < cams.length; k++) if (cams[k].deviceId === camera.deviceId) cur = k;
                        camera.deviceId = cams[(cur + 1) % cams.length].deviceId;
                    } else
                        camera.position = (camera.position === Camera.FrontFace) ? Camera.BackFace : Camera.FrontFace;
"""
if "maple: v4l2loopback cameras" not in s:
    assert old in s
    s = s.replace(old, new, 1)
    open(f, "w").write(s)
print("patched")
