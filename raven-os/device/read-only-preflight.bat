@echo off
setlocal
set OUT=%~dp0preflight-output.txt
echo Raven G8142 READ-ONLY PREFLIGHT>"%OUT%"
echo Date: %DATE% %TIME%>>"%OUT%"
echo.>>"%OUT%"
echo === ADB devices ===>>"%OUT%"
adb devices -l >>"%OUT%" 2>&1
echo.>>"%OUT%"
echo === Fastboot devices ===>>"%OUT%"
fastboot devices >>"%OUT%" 2>&1
echo.>>"%OUT%"
echo === Fastboot product ===>>"%OUT%"
fastboot getvar product >>"%OUT%" 2>&1
echo.>>"%OUT%"
echo === ADB properties (if Android booted) ===>>"%OUT%"
adb shell getprop ro.product.device >>"%OUT%" 2>&1
adb shell getprop ro.build.fingerprint >>"%OUT%" 2>&1
echo.>>"%OUT%"
echo === Recovery/Android partition names (if adb shell available) ===>>"%OUT%"
adb shell "ls -l /dev/block/bootdevice/by-name 2>/dev/null || ls -l /dev/block/by-name 2>/dev/null" >>"%OUT%" 2>&1
echo.>>"%OUT%"
echo Finished. This script does not read raw partitions or write to the phone.>>"%OUT%"
echo Saved: %OUT%
echo Review and redact serial numbers and other identifiers before sharing.
endlocal
