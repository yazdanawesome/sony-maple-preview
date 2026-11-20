#!/usr/bin/python3
# repowerd device config for maple: config-default.xml + auto-brightness enabled with a curve for the
# SLPI light sensor (qcom_smgr reports ADC counts, scale 1: covered ~0-6, room ~50-80, lamp ~260-400;
# user-tested 2026-11-18).
# usage: mk-repowerd-maple.py <out config-maple.xml> [config-default.xml]
import re, sys
src = sys.argv[2] if len(sys.argv) > 2 else "/usr/share/repowerd/device-configs/config-default.xml"
s = open(src).read()
s = s.replace('<bool name="config_automatic_brightness_available">false</bool>',
              '<bool name="config_automatic_brightness_available">true</bool>')
assert '<bool name="config_automatic_brightness_available">true</bool>' in s
levels = [2, 5, 10, 25, 50, 100, 200, 400, 800]
values = [10, 18, 35, 60, 85, 115, 150, 200, 245, 255]
def arr(name, items):
    return '<integer-array name="%s">\n%s    </integer-array>' % (
        name, "".join("        <item>%d</item>\n" % v for v in items))
for name, items in (("config_autoBrightnessLevels", levels), ("config_autoBrightnessLcdBacklightValues", values)):
    pat = re.compile(r'<integer-array name="%s">.*?</integer-array>' % name, re.S)
    if pat.search(s):
        s = pat.sub(arr(name, items), s, count=1)
    else:
        s = s.replace("</resources>", "    " + arr(name, items) + "\n</resources>")
    assert s.count('name="%s"' % name) == 1
open(sys.argv[1], "w").write(s)
print("ok")
