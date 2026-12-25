import importlib.util
from pathlib import Path
import struct
import unittest

spec = importlib.util.spec_from_file_location("gate", Path(__file__).with_name("check-maple-dtb.py"))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def fixture(ufs="disabled", phy="disabled", sd="okay", cprh=False, osm=False,
            root="sony,xperia-maple", include_ufs=True):
    names = b"compatible\0status\0"
    word = lambda n: struct.pack(">I", n)
    pad = lambda b: b + bytes(-len(b) % 4)
    node = lambda s: word(1) + pad(s.encode()+b"\0")
    end = word(2)

    def prop(name, vals):
        data = b"".join(v.encode()+b"\0" for v in vals)
        return word(3) + word(len(data)) + word(names.index(name.encode()+b"\0")) + pad(data)

    def device(name, compatible, status):
        return node(name) + prop("compatible", [compatible]) + (prop("status", [status]) if status else b"") + end
    s = node("") + prop("compatible", [root, "qcom,msm8998"]) + node("soc@0")
    if include_ufs:
        s += device("ufshc@1da4000", "qcom,msm8998-ufshc", ufs)
    s += device("phy@1da7000", "qcom,msm8998-qmp-ufs-phy", phy)
    s += device("mmc@c0a4900", "qcom,msm8998-sdhci", sd)
    if cprh:
        s += device("power-controller@179c8000", "qcom,msm8998-cprh", "okay")
    if osm:
        s += device("cpufreq_hw@17814800", "qcom,cpufreq-hw-8998", "okay")
    s += end + end + word(9)
    start = 56
    st = start + len(s)
    return struct.pack(">10I", 0xd00dfeed, st+len(names), start, st, 40, 17, 16, 0,
                       len(names), len(s)) + bytes(16) + s + names


class Gate(unittest.TestCase):
    def test_candidate(self):
        r = gate.audit(fixture())
        self.assertEqual(r["static_policy"], "PASS")
        self.assertEqual(r["device_boot_approval"], "NOT_APPROVED")

    def test_unsafe(self):
        for args in ({"ufs":"okay"}, {"ufs":None}, {"phy":"okay"}, {"sd":"disabled"},
                     {"cprh":True}, {"osm":True}, {"include_ufs":False}, {"root":"wrong"}):
            with self.subTest(args=args):
                self.assertEqual(gate.audit(fixture(**args))["static_policy"], "BLOCK")

    def test_corrupt(self):
        for b in (b"", fixture()[:-1], b"bad!" + fixture()[4:]):
            with self.subTest(size=len(b)):
                with self.assertRaises(ValueError):
                    gate.audit(b)


if __name__ == "__main__":
    unittest.main()
