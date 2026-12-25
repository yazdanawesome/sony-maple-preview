# Sony Xperia XZ Premium Dual (G8142 / maple) bring-up

## Evidence and exact source pins

The community developer preview reports a mainline Linux 6.18-based Ubuntu Touch 24.04 system tested on one G8142. Its README currently documents:

- Maple kernel fork tree: `e907ec4fc7129b5335b56cffe552d659a8feb9d6`
- msm8998-mainline base: `4e0c53280d9757b3872d3823b9f94066669aa388`
- branch: `qcom-msm8998-6.18.y`
- 73 kernel patches in the preview repository
- old pmaports snapshot: `aa9b5f03f3dd0513c2e67ca967afbb93717886a7`

Upstream reports working display/touch/GPU/Wi-Fi/audio/cameras/sensors on its tested device, but Bluetooth, SIM and GPS were not tested by that author; suspend has occasional hangs. The exact RAM-boot helper output had not yet been booted on the phone. This is WIP, not an installer-ready image.

## Mandatory constraints

- **Do not enable UFS.** The upstream project warns that enabling it can erase the bootloader and brick the phone.
- **Do not flash or erase.** First target is a microSD-based, temporary RAM boot after exact image-format and G8142 compatibility checks.
- Keep device firmware, modem NV, Trim Area and calibration data local. Do not upload or share full dumps.
- Do not assume that a G8141 image is suitable for G8142. The Android trees distinguish `maple` and `maple_dsds` even where shared components exist.

## Kernel build reference (not a one-click installer)

On a Linux build host, after fetching and inspecting the source and patches:

```sh
git clone -b qcom-msm8998-6.18.y https://github.com/msm8998-mainline/linux.git
cd linux
git switch -c maple-preview 4e0c53280d9757b3872d3823b9f94066669aa388
# From the sibling sony-maple-preview checkout:
git am ../sony-maple-preview/kernel/*.patch
make ARCH=arm64 msm8998_defconfig maple.config
make -j4 ARCH=arm64 Image qcom/msm8998-sony-xperia-yoshino-maple.dtb
```

This alone does not produce a complete bootable phone image. The rootfs, kernel modules, Maple initramfs, boot image packaging and locally extracted firmware must match. The preview documents a pmbootstrap-based workflow and an ext4 microSD second partition; follow the current upstream README exactly and review every script before running it.

## Device-specific identity

The mainline DTS identifies the platform as `sony,xperia-maple` and `qcom,msm8998`. G8142 is the dual-SIM variant. Older Android build trees use `maple_dsds` for G8142; do not mix Android vendor/device blobs into a mainline Linux rootfs.

## Exit criteria before any phone boot

1. Verify the source commits and patch application without conflicts.
2. Build kernel, DTB, modules, initramfs and rootfs from the same source state.
3. Inspect image headers, addresses, DTB compatibility, initramfs contents and hashes.
4. Confirm the temporary boot method and exact G8142 support with the maintainer's current instructions.
5. Confirm microSD layout and preserve a full card image before writing to the card.
6. Have a verified recovery route and a known-good LineageOS/TWRP backup.
7. Only then consider a temporary `fastboot boot` test. Never use `fastboot flash` in this project phase.
