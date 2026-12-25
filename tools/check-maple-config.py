#!/usr/bin/env python3
"""Fail-closed validation for the pinned Maple SD-only candidate; not boot approval."""
import argparse
import json
from pathlib import Path
import re

ASSIGN = re.compile(r"(CONFIG_[A-Za-z0-9_]+)=(.+)")
UNSET = re.compile(r"# (CONFIG_[A-Za-z0-9_]+) is not set")
REQUIRED_OFF = ("CONFIG_MODULES", "CONFIG_SCSI_UFSHCD", "CONFIG_PHY_QCOM_QMP_UFS")
DEPENDENT_OFF = ("CONFIG_SCSI_UFSHCD_PLATFORM", "CONFIG_SCSI_UFS_QCOM")
UFS_PREFIXES = ("CONFIG_SCSI_UFSHCD", "CONFIG_SCSI_UFS_", "CONFIG_PHY_QCOM_QMP_UFS")
LINKED_PREFIXES = ("ufshcd_", "ufs_qcom_", "qmp_ufs_")
NM_ROW = re.compile(r"^[0-9a-fA-F]+\s+\S\s+(\S+)$")

def parse_config(text):
    result = {}
    for line_no, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        a, u = ASSIGN.fullmatch(line), UNSET.fullmatch(line)
        if a:
            key, value = a.groups()
        elif u:
            key, value = u.group(1), "n"
        elif line.startswith(("CONFIG_", "# CONFIG_")):
            raise ValueError(f"invalid config entry at line {line_no}")
        else:
            continue
        if key in result:
            raise ValueError(f"duplicate config entry: {key}")
        result[key] = value
    if not result:
        raise ValueError("empty config")
    return result

def validate(config_text, fragment_text, expected_count=None, symbols_text=None):
    config, fragment = parse_config(config_text), parse_config(fragment_text)
    errors = []
    observed = {}
    if expected_count is not None and len(fragment) != expected_count:
        errors.append(f"expected {expected_count} fragment settings, got {len(fragment)}")
    for key in REQUIRED_OFF:
        observed[key] = config.get(key, "absent")
        if config.get(key) != "n":
            errors.append(f"{key} must be explicitly disabled")
    for key in DEPENDENT_OFF:
        observed[key] = config.get(key, "absent")
        if key in config and config[key] != "n":
            errors.append(f"{key} must be absent or disabled")
    for key, value in sorted(config.items()):
        if key.startswith(UFS_PREFIXES) and value in ("y", "m"):
            errors.append(f"UFS driver option enabled: {key}={value}")
        if value == "m":
            errors.append(f"module selected: {key}")
    matched = 0
    for key, expected in sorted(fragment.items()):
        actual = config.get(key)
        if actual == expected:
            matched += 1
        else:
            errors.append(f"fragment mismatch: {key}, expected {expected}, observed {actual}")
    linked = {"checked": False}
    if symbols_text is not None:
        symbols = [
            match.group(1)
            for line in symbols_text.splitlines()
            if (match := NM_ROW.fullmatch(line.strip()))
        ]
        forbidden = sorted({name for name in symbols if name.startswith(LINKED_PREFIXES)})
        linked = {"checked": True, "defined_symbols": len(symbols), "forbidden": forbidden}
        if not symbols:
            errors.append("no defined symbols parsed; linked-image check unavailable")
        if forbidden:
            errors.append(f"linked UFS driver symbols found: {len(forbidden)}")
    return {
        "status": "PASS" if not errors else "BLOCK",
        "device_boot_approval": "NOT_APPROVED",
        "config": observed,
        "fragment_settings": len(fragment),
        "fragment_matched": matched,
        "linked_symbols": linked,
        "errors": errors,
    }

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config", type=Path)
    p.add_argument("fragment", type=Path)
    p.add_argument("--expected-fragment-count", type=int)
    p.add_argument("--symbols", type=Path, help="output of target nm --defined-only vmlinux")
    a = p.parse_args()
    try:
        result = validate(
            a.config.read_text(),
            a.fragment.read_text(),
            a.expected_fragment_count,
            a.symbols.read_text() if a.symbols else None,
        )
    except (OSError, UnicodeError, ValueError) as e:
        result = {"status": "BLOCK", "device_boot_approval": "NOT_APPROVED", "errors": [str(e)]}
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "PASS" else 1

if __name__ == "__main__":
    raise SystemExit(main())
