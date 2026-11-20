# Licensing

The original Maple scripts, Python and C utilities, tests and documentation
are available under **MIT**, except where a file declares other
terms or incorporates material under different terms. This grant does not
relicense other people's code or apply to device or firmware data.

- `kernel/`: Linux kernel changes, under the terms in the respective upstream
  source headers and [Linux licensing rules](https://www.kernel.org/doc/html/latest/process/license-rules.html).
  The kernel baseline's licensing notices and patch authors are retained.
- `pmaports/`: postmarketOS packaging changes under the corresponding
  [pmaports terms](https://gitlab.postmarketos.org/postmarketOS/pmaports/-/blob/aa9b5f03f3dd0513c2e67ca967afbb93717886a7/LICENSE).
  Package upstream terms are recorded in their recipes. The ta-service
  portions retain their BSD-3-Clause copyright notices and license terms.
- `ut/libcamera-imx400.patch` and `ut/v4l2-relayd-appsink-nosync.patch`: patches
  to those upstream components, under the terms of the respective files being
  patched. No binary copies of those components are included.
- `ut/imx258-softisp.yaml`: CC0-1.0, as marked in the file.

No Sony or Qualcomm firmware, factory calibration, or per-device information
is granted a license or distributed here.
