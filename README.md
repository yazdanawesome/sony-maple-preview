# Sony Xperia XZ Premium (maple): mainline Linux developer preview

Source and build notes for the Sony Xperia XZ Premium (MSM8998, yoshino).
Ubuntu Touch 24.04 with Lomiri has been tested on one **G8142**. G8141 is
not verified here. The postmarketOS packaging is included; the older Phosh
build booted on the same phone, but has not been retested with all changes below.
The kernel and device tree rebuild from the published sources. The new
RAM-boot helper's output has been checked for layout, but that exact image
has not yet been booted on the phone. This is not an official UBports or
postmarketOS release.

## Before trying this

- **Do not enable UFS.** The upstream yoshino device tree warns that it can
  erase the bootloader and brick the phone. This port runs from microSD.
- Unlocking the bootloader erases data; understand Sony's unlock implications
  and back up your own device first. Test with `fastboot boot`, not flashing.
  This source release contains no commands that repartition an SD card.
- No ready-made images, Sony firmware, per-device calibration, modem NV, Trim
  Area data, or private photos are included. If a feature needs your own
  firmware or factory data, keep those files local and do not share a dump.
- Do not post complete boot logs or camera frames. Redact device identifiers,
  account names, credentials and locations from anything you share.

## Kernel

- Fork branch: [Boomerangz/linux `maple-cpufreq`](https://github.com/Boomerangz/linux/tree/maple-cpufreq).
  Tested source tree at `e907ec4fc7129b5335b56cffe552d659a8feb9d6`.
- Base: [msm8998-mainline/linux `qcom-msm8998-6.18.y`](https://github.com/msm8998-mainline/linux/tree/qcom-msm8998-6.18.y)
  at `4e0c53280d9757b3872d3823b9f94066669aa388`. The same changes are provided as 73 patches in `kernel/`.

To apply the series yourself, from a directory next to this checkout:

```sh
git clone -b qcom-msm8998-6.18.y https://github.com/msm8998-mainline/linux.git
cd linux
git switch -c maple-preview 4e0c53280d9757b3872d3823b9f94066669aa388
git am ../sony-maple-preview/kernel/*.patch
make ARCH=arm64 msm8998_defconfig maple.config
make -j4 ARCH=arm64 Image qcom/msm8998-sony-xperia-yoshino-maple.dtb
```

Use an arm64 Linux build host with standard Linux kernel build dependencies
(GCC, make, flex, bison, bc, pkg-config, OpenSSL development headers); for a
cross build set `CROSS_COMPILE` consistently. To get kernel modules and the
initramfs in the expected packaging, build via pmbootstrap as below.

## postmarketOS packages and boot template

The `pmaports/` patches apply to
[`aa9b5f03f3dd0513c2e67ca967afbb93717886a7`](https://gitlab.postmarketos.org/postmarketOS/pmaports/-/commit/aa9b5f03f3dd0513c2e67ca967afbb93717886a7).
Use a separate worktree; this is an old edge snapshot, not a patchset for the
latest pmaports. `git am` the five patches in order, then point pmbootstrap at
that checkout and select `sony-maple`.

```sh
pmbootstrap build --force --src="$HOME/linux" linux-sony-maple
pmbootstrap build ta-service-yoshino device-sony-maple
```

Use `--src`, since the original package recipe pins the older published tree.
The `firmware-sony-maple` patch is a recipe, not an archive of firmware.
Populate it locally from your own device before building dependent packages.
The patches include `temp/qtmir` for the Lomiri touch-coordinate fix; the
Phosh build does not need that package.

## Ubuntu Touch root and RAM boot

This is a manual developer setup, not a single-command installer. Start from
an arm64 **mainline** UBports PDK rootfs (series `24.04-2.x`, not an Android
HAL image). The project used UBports'
[`rootfs-builder-debos` revision `608c8ff0`](https://gitlab.com/ubports/development/core/rootfs-builder-debos/-/tree/608c8ff0ad11cb8c1d7ac291f58289b83a7ad29a)
as a source reference. The PDK archive used during bring-up was
`ubuntu-touch-pdk-img-arm64.raw.xz`; work against an extracted **copy** of
the ext4 rootfs (third partition of the PDK image), not a mounted live phone.
The customization step was checked on a clean copy of that PDK in an arm64
VM using the source package tree reconstructed from `pmaports/` and a locally
supplied firmware package. This does not validate a fresh installation with
every optional phone-specific component configured.

1. In a disposable arm64 build VM, mount the PDK rootfs to a directory, then
   run `sh ut/customize.sh <mounted-rootfs> <patched-pmaports> <local-apk-dir> <ssh-public-key>`
   as root. It customizes the mounted rootfs, not the build host. Supply your
   own `firmware-sony-maple-1-r2.apk`; no PIN or development password is set
   by the script. Review SSH key access and set your own lock screen PIN.
2. The loop boot expects a prepared ext4 microSD second partition, with
   `ut/boot.img` and `ut/root.img` as filesystem images on that partition.
   Obtain the pmOS Android-v0 boot image/initramfs locally from a Maple
   package build (the initramfs must contain `/usr/share/maple/maple-init`).
   The helper uses its load addresses and ramdisk; it does not copy the
   command line. The rootfs and boot filesystem must have matching modules
   and kernel artifacts. Never use a pre-existing SD card as a test target
   without first backing it up.
3. On the host, make a RAM-test image from your local artifacts:

   ```sh
   python3 tools/mk-ram-boot.py <pmos-boot-template.img> <Image-or-Image.gz> <maple.dtb> maple-try.img
   fastboot boot maple-try.img
   ```

   Booting from temporary RAM does not install this kernel to the phone.
   If the experimental system fails to boot, power-cycle back into the
   previously installed system. Do not enable UFS as a recovery step.
4. Provision device-unique modem and sensor data from your own phone, only
   on your own filesystem. The system setup expects the TA and rmtfs copies
   locally; those files are not prerequisites for building the kernel.
   `ut/sensors-setup.sh` expects a locally built `sns-reg` with the MSM8998
   registry group map and a private registry from your own `persist`.

## Camera and tests

- libcamera **v0.8.0**, revision `df8e348d64b4932a0676256ed24f0da3ee9438bc`:
  apply `ut/libcamera-imx400.patch` before building.
  Meson options used: `--prefix=/usr/local --buildtype=release -Dpipelines=simple
  -Dipas=softisp -Dcam=enabled -Dgstreamer=enabled -Dqcam=disabled -Dv4l2=enabled
  -Dudev=disabled`. Set up system DMA heap permissions for the `video` group.
- v4l2-relayd Ubuntu source **0.1.2-0ubuntu3**, with
  `ut/v4l2-relayd-appsink-nosync.patch`. Build the patched binary and install
  it in `/usr/local/bin`. `ut/camera-relay-setup.sh` expects the local
  arm64 package `v4l2-relayd_maple_arm64.deb` in `ut/`, repacked without the
  DKMS dependency because this kernel builds v4l2loopback in. Run that script
  from `ut/` on the target, not on the host.
- The rear camera and autofocus need private Sony module files. The drivers
  document the expected paths (`sony/imx400-2528x1896.bin`,
  `sony/bu64747-{xfw,xcf}.bin`). Without them, the front-camera work and
  synthetic RAW tests remain available. No module calibration is included.
- The rear still pipeline handles 4.8 MP RAW10, CPU demosaic, automatic
  three-frame alignment and optional longer exposure in low light. Flash uses
  the preview path. 19 MP is not implemented. The 140 ms probe is a test
  option; the automatic exposure bracket remains capped at about 69 ms.
- Run `python3 -B ut/tools/test-maple-photo.py` with NumPy and Pillow.
  `--benchmark 5` exercises 4.8 MP synthetic data. On a device with an
  installed camera pipeline, `sudo maple-still --mode night --probe` prints
  summary statistics and discards JPEG output.
- `python3 -B tools/test-mk-ram-boot.py` checks the image layout and verifies
  that the template's command line and metadata are not copied.

### Status on Ubuntu Touch

Tested on the G8142: display/GPU, touch, Wi-Fi, charging, suspend/resume (rare
hangs still occur), CPU frequency scaling, speakers/earpiece/headphones,
both cameras at their current modes, and basic sensors. Bluetooth controller
and GNSS NMEA work at the interface level; pairing and an outdoor location fix
are unverified. Voice calls, SMS and cellular data have not been tested.

## Credits

This port builds on msm8998-mainline and SoMainline, the Porthole Pixel 2 XL
camera work, the gts3lwifi audio work, and the UBports and postmarketOS projects.
The kernel and package patches retain their authorship and applicable
upstream terms. See `LICENSING.md` for copyright and scope.
