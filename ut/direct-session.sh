#!/bin/sh
# Run the Ubuntu Touch session directly on KMS (no lightdm / lomiri-system-compositor):
# with the nested Mir 1 setup only the first frames of lomiri reached the screen on msm.
# Usage: direct-session.sh [rootfs]   (empty = running system)
R=${1:-}
S=$R/etc/systemd/system

# A real logind session on seat0/tty7 (like a display manager would open), so that
# logind/polkit see an active graphical session for phablet.
cat > $R/etc/pam.d/maple-ut <<'X'
#%PAM-1.0
auth     requisite  pam_nologin.so
auth     required   pam_permit.so
@include common-account
session  required   pam_limits.so
session  required   pam_unix.so
session  required   pam_loginuid.so
session  optional   pam_keyinit.so force revoke
session  optional   pam_systemd.so class=user type=mir desktop=ubuntu-touch
session  required   pam_env.so readenv=1
session  required   pam_env.so readenv=1 user_readenv=1 envfile=/etc/default/locale
X
cat > $S/maple-ut-session.service <<'X'
[Unit]
Description=Ubuntu Touch session on seat0 (Lomiri directly on KMS)
After=systemd-user-sessions.service systemd-logind.service dbus.service accounts-daemon.service
Conflicts=getty@tty7.service

[Service]
User=phablet
PAMName=maple-ut
TTYPath=/dev/tty7
TTYReset=yes
TTYVHangup=yes
StandardInput=tty
StandardOutput=journal
StandardError=journal
UtmpIdentifier=tty7
UtmpMode=user
Environment=XDG_SESSION_TYPE=mir XDG_SESSION_CLASS=user XDG_SESSION_DESKTOP=ubuntu-touch
ExecStartPre=+/usr/bin/chvt 7
ExecStart=/usr/bin/ubuntu-touch-session
Restart=always
RestartSec=3

[Install]
WantedBy=graphical.target
X
mkdir -p $S/graphical.target.wants
ln -sf ../maple-ut-session.service $S/graphical.target.wants/maple-ut-session.service
ln -sf /usr/lib/systemd/system/graphical.target $S/default.target

# earlier variant: user service + linger
rm -f $R/etc/systemd/user/maple-ut-session.service $R/etc/systemd/user/default.target.wants/maple-ut-session.service
rm -f $R/var/lib/systemd/linger/phablet

# lightdm would start lomiri-system-compositor (also pulled in directly, not only via the alias)
ln -sf /dev/null $S/display-manager.service
ln -sf /dev/null $S/lightdm.service

# Mir falls back to opening /dev/input itself
sed -i '/^input:/{/phablet/!s/$/,phablet/;s/:,phablet/:phablet/}' $R/etc/group

# keyd has no config here; its virtual pointer/keyboard put a mouse cursor on screen
# and make the shell think a hardware keyboard is attached (no on-screen keyboard)
ln -sf /dev/null $S/keyd.service

# repowerd suspends through /sys/power/state itself (libsuspend "legacy"), bypassing logind
# inhibitors and masked sleep targets; that drops the USB network. The optional blocker
# (maple-no-suspend, a repowerd sys-state hold) is installed by maple-extras.sh, disabled.
mkdir -p $S/multi-user.target.wants

# freedreno's a5xx blitter corrupts Qt's glyph cache and later partial updates
# (text turned into scattered letters, changes did not show up): use the 3D path
mkdir -p $R/etc/systemd/user.conf.d
printf '[Manager]\nDefaultEnvironment=FD_MESA_DEBUG=noblit\n' > $R/etc/systemd/user.conf.d/maple-mesa.conf
for d in lomiri-full-greeter lomiri-full-shell; do
	mkdir -p $R/etc/systemd/user/$d.service.d
	# libmaple-dragdist.so (tools/maple-dragdist.c, built by customize.sh): bigger touch
	# slop for the shell, taps were turned into flicks by normal finger movement
	# /etc/maple/mir.env (written by /usr/libexec/maple/mir-flip, tools/maple-mir-flip.py):
	# Mir platform module with pipelined page flips, 30 -> 50+ fps on the command-mode panel
	printf '[Service]\nEnvironment=FD_MESA_DEBUG=noblit\nEnvironment=LD_PRELOAD=/usr/lib/aarch64-linux-gnu/libmaple-dragdist.so\nEnvironmentFile=-/etc/maple/mir.env\n' \
		> $R/etc/systemd/user/$d.service.d/zz-maple.conf
done
if [ -x $R/usr/libexec/maple/mir-flip ]; then
	if [ -n "$R" ]; then chroot $R /usr/libexec/maple/mir-flip; else /usr/libexec/maple/mir-flip; fi
	cat > $R/etc/apt/apt.conf.d/99maple-mir-flip <<'X'
// re-create the patched Mir platform module (or drop it) after package changes
DPkg::Post-Invoke { "if [ -x /usr/libexec/maple/mir-flip ]; then /usr/libexec/maple/mir-flip || true; fi"; };
X
fi

# GPU: with the default 257 MHz floor simple_ondemand ramps up too late for short
# animations; 414 MHz gives the same frame rate as the 710 MHz maximum
mkdir -p $R/etc/udev/rules.d
cat > $R/etc/udev/rules.d/90-maple-gpu-freq.rules <<'X'
ACTION=="add", SUBSYSTEM=="devfreq", KERNEL=="5000000.gpu", ATTR{min_freq}="414000000"
X

# accountsservice's SetLanguage never replies when /etc/default/locale has no LANG
# (Ubuntu patch: user_locale_validate() returns NULL without an error) and the
# wizard's language page then blocks Lomiri's GUI thread forever
grep -q '^LANG=' $R/etc/default/locale 2>/dev/null || echo 'LANG=en_US.UTF-8' >> $R/etc/default/locale

# ciborium (external storage manager) tries to mount the SD card partitions this system
# boots from (the main postmarketOS install) and can offer to format them: keep it off
ln -sf /dev/null $R/etc/systemd/user/ciborium.service
# mtp-server's usb-moded watcher restarts every second without usb-moded
ln -sf /dev/null $R/etc/systemd/user/mtp-server-usb-moded-watcher.service

# repowerd still expects lomiri-system-compositor's D-Bus API (display on/off, power
# button and user activity signals): /usr/libexec/maple/lsc-shim (tools/maple-lsc-shim.py,
# installed by customize.sh) provides it
cat > $S/maple-lsc-shim.service <<'X'
[Unit]
Description=Stand-in for lomiri-system-compositor's D-Bus API (repowerd)
After=dbus.service
Before=repowerd.service
[Service]
ExecStart=/usr/bin/python3 /usr/libexec/maple/lsc-shim
Restart=always
RestartSec=2
[Install]
WantedBy=multi-user.target
X
ln -sf ../maple-lsc-shim.service $S/multi-user.target.wants/maple-lsc-shim.service

# A modem (MSS) crash was followed by "port failed halt" during automatic recovery and
# then a hard reset of the whole phone. SIM/modem are not used yet: let a crashed modem
# stay down instead of taking the system with it.
mkdir -p $R/etc/udev/rules.d
cat > $R/etc/udev/rules.d/90-maple-mss-no-recovery.rules <<'X'
ACTION=="add", SUBSYSTEM=="remoteproc", ATTR{name}=="4080000.remoteproc", ATTR{recovery}="disabled"
X
