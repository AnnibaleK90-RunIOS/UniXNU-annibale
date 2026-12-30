#!/bin/bash
set -u
BOOT=${1:?boot.img}
OUT=${2:?tty output path}
SERIAL=35a6698b

# 1. Android -> LK bootloader
adb -s "$SERIAL" reboot bootloader >/dev/null 2>&1 || true

# 2. wait for LK fastboot
ok=0
for i in $(seq 1 300); do
  if fastboot devices 2>/dev/null | grep -q "$SERIAL"; then ok=1; break; fi
  sleep 0.2
done
if [ "$ok" != 1 ]; then echo "NO_FASTBOOT"; exit 1; fi

# 3. boot image (UEFI menu auto-continues after 5s; no UEFI USB debug)
fastboot -s "$SERIAL" boot "$BOOT" 2>&1 | tail -5

# 4. capture kernel-side T733 serial
sudo -n systemctl stop ModemManager 2>/dev/null || true
sudo python3 /tmp/tty-read-now.py "$OUT" 120

# 5. wait for automatic return to Android
ok=0
for i in $(seq 1 240); do
  if adb devices 2>/dev/null | grep -qE "^$SERIAL[[:space:]]+device"; then ok=1; break; fi
  sleep 0.5
done
if [ "$ok" = 1 ]; then echo "BACK_TO_ANDROID"; else echo "NO_ANDROID_YET"; fi
