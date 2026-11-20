#!/usr/bin/python3
"""Pipelined page flips for Mir 1.8 on the XZ Premium's command-mode panel.

mir::graphics::mesa::DisplayBuffer::post() waits for the page flip it has just
scheduled when there is a single output ("we can afford to wait ... making us
double-buffered"). On a DSI command-mode panel the flip-done event arrives only
at the end of the panel transfer, right before the next TE, so rendering the next
frame always misses that TE: the shell ran at exactly 30 fps. Skipping that wait
(the multi-output code path; post() still waits for the previous flip before it
schedules the next one) gives 50-56 fps here.

This writes a patched copy of the platform module (one conditional branch turned
into a NOP) to /usr/lib/aarch64-linux-gnu/mir1/maple/ and the environment file
/etc/maple/mir.env that points Lomiri at it. If the installed module does not
contain the expected instructions (another Mir build), both are removed and Lomiri
uses the stock module. Re-run after Mir upgrades (an apt hook does that).
"""
import os, struct, sys

SRC = "/usr/lib/aarch64-linux-gnu/mir1/server-platform/graphics-mesa-kms.so.16"
DST_DIR = "/usr/lib/aarch64-linux-gnu/mir1/maple"
DST = DST_DIR + "/graphics-mesa-kms.so.16"
ENV = "/etc/maple/mir.env"

# mir1-platform-graphics-mesa-kms16 1.8.3-0ubports1 (UT 24.04-2.x, arm64), post():
#   cmp x0, #0x10          ; outputs.size() == 1 (16-byte shared_ptr elements)
#   b.eq <wait_for_page_flip, then continue>
#   mov x21, #0x32         ; predicted_render_time = 50ms
KNOWN = {0x24848: (0xf100401f, 0x54000680, 0xd2800655)}
NOP = 0xd503201f


def remove(why):
    for f in (ENV, DST):
        try:
            os.remove(f)
        except FileNotFoundError:
            pass
    print("maple-mir-flip: stock module in use:", why)


def main():
    try:
        data = bytearray(open(SRC, "rb").read())
    except OSError as e:
        return remove(e)
    for off, (before, branch, after) in KNOWN.items():
        words = struct.unpack_from("<3I", data, off - 4)
        if words == (before, branch, after):
            struct.pack_into("<I", data, off, NOP)
            os.makedirs(DST_DIR, exist_ok=True)
            tmp = DST + ".new"
            with open(tmp, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o644)
            os.replace(tmp, DST)
            os.makedirs(os.path.dirname(ENV), exist_ok=True)
            with open(ENV, "w") as f:
                f.write("MIR_SERVER_PLATFORM_GRAPHICS_LIB=%s\n" % DST)
            print("maple-mir-flip: patched module at", DST)
            return
    remove("unknown build of " + SRC)


main()
