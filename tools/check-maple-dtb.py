#!/usr/bin/env python3
"""Fail-closed, dependency-free policy gate for a compiled Maple DTB."""
import argparse
import json
from pathlib import Path
import struct
import sys


def parse_fdt(data):
    if len(data) < 40:
        raise ValueError("truncated FDT header")
    magic, total, start, strings, _, version, last, _, slen, size = struct.unpack_from(">10I", data)
    if (magic != 0xd00dfeed or version != 17 or last > 17
            or total != len(data) or start < 40 or strings < 40
            or start % 4 or start + size > total or strings + slen > total
            or not (start + size <= strings or strings + slen <= start)):
        raise ValueError("invalid or unsupported FDT header")
    limit = start + size
    nodes, stack = {}, []
    pos = start

    def cstring(offset, end):
        stop = data.find(b"\0", offset, end)
        if stop < 0:
            raise ValueError("unterminated FDT string")
        return data[offset:stop].decode("ascii"), stop + 1

    while pos + 4 <= limit:
        token, = struct.unpack_from(">I", data, pos)
        pos += 4
        if token == 1:  # BEGIN_NODE
            name, pos = cstring(pos, limit)
            pos = (pos + 3) & ~3
            if (not stack and (name or nodes)) or (stack and (not name or "/" in name)):
                raise ValueError("invalid FDT node name")
            stack.append(name)
            node = "/".join(stack) or "/"
            if node in nodes:
                raise ValueError("duplicate FDT node")
            nodes[node] = {}
        elif token == 2:  # END_NODE
            if not stack:
                raise ValueError("unbalanced FDT")
            stack.pop()
        elif token == 3:  # PROP
            if not stack or pos + 8 > limit:
                raise ValueError("invalid FDT property")
            length, offset = struct.unpack_from(">II", data, pos)
            pos += 8
            if offset >= slen or pos + length > limit:
                raise ValueError("invalid FDT property bounds")
            name, _ = cstring(strings + offset, strings + slen)
            props = nodes["/".join(stack) or "/"]
            if name in props:
                raise ValueError("duplicate FDT property")
            props[name] = data[pos:pos + length]
            pos = (pos + length + 3) & ~3
        elif token == 4:
            continue
        elif token == 9:
            if stack or "/" not in nodes or pos != limit:
                raise ValueError("invalid FDT end")
            return nodes
        else:
            raise ValueError(f"unknown FDT token {token}")
    raise ValueError("missing FDT end")


def strings(props, key):
    value = props.get(key)
    if value is None:
        return []
    if not value or not value.endswith(b"\0"):
        raise ValueError(f"invalid string property: {key}")
    return value[:-1].decode("ascii").split("\0")


TARGETS = {
    "ufs_controller": ("/soc@0/ufshc@1da4000", "qcom,msm8998-ufshc", "disabled"),
    "ufs_phy": ("/soc@0/phy@1da7000", "qcom,msm8998-qmp-ufs-phy", "disabled"),
    "microsd": ("/soc@0/mmc@c0a4900", "qcom,msm8998-sdhci", "okay"),
    "cprh": ("/soc@0/power-controller@179c8000", "qcom,msm8998-cprh", "deferred"),
    "osm": ("/soc@0/cpufreq_hw@17814800", "qcom,cpufreq-hw-8998", "deferred"),
}


def audit(data):
    nodes = parse_fdt(data)
    compatible = strings(nodes["/"], "compatible")
    errors = []
    observed = {}
    if "sony,xperia-maple" not in compatible or "qcom,msm8998" not in compatible:
        errors.append("root compatible does not identify Sony Maple / MSM8998")
    for label, (path, compat, expected) in TARGETS.items():
        matches = [p for p, props in nodes.items() if compat in strings(props, "compatible")]
        props = nodes.get(path)
        # A missing status is enabled by DT convention. Only explicit disabled is accepted.
        status = "absent" if props is None else ",".join(strings(props, "status")) or "implicit-enabled"
        observed[label] = {"path": path, "status": status, "matching_nodes": matches}
        if expected == "deferred":
            if props is not None or matches:
                errors.append(f"{label} present; deferred until separately reviewed")
        elif props is None or path not in matches:
            errors.append(f"{label} absent or incompatible")
        elif status != expected:
            errors.append(f"{label}: expected {expected}, got {status}")
        # The SoC has another SD controller, so do not forbid its shared compatible.
        if label in ("ufs_controller", "ufs_phy") and any(p != path for p in matches):
            errors.append(f"{label}: unexpected duplicate compatible node")
    return {"compatible": compatible, "observed": observed,
            "static_policy": "BLOCK" if errors else "PASS",
            "device_boot_approval": "NOT_APPROVED", "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dtb", type=Path)
    args = parser.parse_args()
    try:
        result = audit(args.dtb.read_bytes())
    except (OSError, ValueError, UnicodeError, struct.error) as exc:
        result = {"static_policy": "BLOCK", "device_boot_approval": "NOT_APPROVED",
                  "errors": [str(exc)]}
    print(json.dumps(result, indent=2))
    return 0 if result["static_policy"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
