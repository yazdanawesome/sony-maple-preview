"""Host-only policy regression tests. No device access."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("gate", Path(__file__).with_name("check-maple-config.py"))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
SAFE = """# CONFIG_MODULES is not set
# CONFIG_SCSI_UFSHCD is not set
# CONFIG_PHY_QCOM_QMP_UFS is not set
CONFIG_EXAMPLE=y
"""
FRAGMENT = "CONFIG_EXAMPLE=y\n"

class Gate(unittest.TestCase):
    def test_safe_config(self):
        r = gate.validate(SAFE, FRAGMENT, 1)
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["device_boot_approval"], "NOT_APPROVED")
        self.assertFalse(r["linked_symbols"]["checked"])

    def test_explicit_disabled_required(self):
        for required in gate.REQUIRED_OFF:
            with self.subTest(required=required):
                self.assertEqual(gate.validate(SAFE.replace(f"# {required} is not set\n", ""), FRAGMENT)["status"], "BLOCK")

    def test_reject_enabled_driver_and_modules(self):
        for key in gate.REQUIRED_OFF:
            for value in ["y", "m"]:
                with self.subTest(key=key,value=value):
                    self.assertEqual(gate.validate(SAFE.replace(f"# {key} is not set", f"{key}={value}"), FRAGMENT)["status"], "BLOCK")
        for key in gate.DEPENDENT_OFF + ("CONFIG_SCSI_UFS_EXAMPLE", "CONFIG_OTHER_DRIVER"):
            self.assertEqual(gate.validate(SAFE+f"{key}=m\n", FRAGMENT)["status"], "BLOCK")
        self.assertEqual(gate.validate(SAFE+"CONFIG_SCSI_UFS_QCOM=y\n", FRAGMENT)["status"], "BLOCK")

    def test_fragment_mismatch_and_count(self):
        self.assertEqual(gate.validate(SAFE, "CONFIG_EXAMPLE=n\n")["status"], "BLOCK")
        self.assertEqual(gate.validate(SAFE, FRAGMENT, 2)["status"], "BLOCK")

    def test_duplicate_malformed_and_empty(self):
        for invalid in (SAFE+FRAGMENT, SAFE+"CONFIG_MALFORMED\n", ""):
            with self.assertRaises(ValueError):
                gate.parse_config(invalid)

    def test_mixed_case_kconfig_symbol(self):
        self.assertEqual(gate.parse_config("# CONFIG_I2C_MUX_PCA954x is not set\n")["CONFIG_I2C_MUX_PCA954x"], "n")

    def test_linked_pass(self):
        r=gate.validate(SAFE,FRAGMENT,1,"00000001 T start_kernel\n00000010 t unrelated\n")
        self.assertEqual(r["status"],"PASS")
        self.assertTrue(r["linked_symbols"]["checked"])
        self.assertEqual(r["linked_symbols"]["defined_symbols"],2)

    def test_linked_block(self):
        for prefix in gate.LINKED_PREFIXES:
            r=gate.validate(SAFE,FRAGMENT,1,f"0000000a T {prefix}example\n")
            self.assertEqual(r["status"],"BLOCK")
        self.assertEqual(gate.validate(SAFE,FRAGMENT,1,"")["status"],"BLOCK")

if __name__ == "__main__":
    unittest.main()
