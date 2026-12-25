#!/usr/bin/env python3
"""K90 UniXNU auto boot / crash-capture loop.

States:
  LK fastboot (35a6698b) -> fastboot boot image
  UEFI fastboot (K90UEFI01) -> read `oem log`, save crash report, reboot-fastboot
  auto-return LK fastboot after a kernel panic -> boot the same image again so the
  next UEFI reads the crash ring and holds the menu for us.
"""
import argparse, re, subprocess, sys, time
from pathlib import Path

LK_SERIAL = "35a6698b"
UEFI_SERIAL = "K90UEFI01"


def run(cmd, timeout=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except subprocess.TimeoutExpired:
        return ""


def fastboot_devices():
    out = run(["fastboot", "devices"], 5)
    devs = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "fastboot":
            devs.append(parts[0])
    return devs


def wait_for_serial(serial, timeout, must_vanish=False, poll=0.25):
    end = time.time() + timeout
    vanished = not must_vanish
    last = time.time()
    while time.time() < end:
        devs = fastboot_devices()
        if must_vanish and not vanished:
            if serial not in devs:
                vanished = True
                last = time.time()
            time.sleep(poll)
            continue
        if serial in devs and vanished and (time.time() - last) >= 0.5:
            return True
        time.sleep(poll)
    return False


def wait_after_boot(timeout=150):
    """Wait until the LK fastboot device disappears, then return whichever fastboot
    endpoint appears next (LK after panic reset or UEFI menu)."""
    end = time.time() + timeout
    vanished = False
    while time.time() < end:
        devs = fastboot_devices()
        if not vanished:
            if LK_SERIAL not in devs and UEFI_SERIAL not in devs:
                vanished = True
            time.sleep(0.25)
            continue
        if UEFI_SERIAL in devs:
            return UEFI_SERIAL
        if LK_SERIAL in devs:
            return LK_SERIAL
        time.sleep(0.25)
    return None


def fastboot_boot(img):
    out = run(["fastboot", "-s", LK_SERIAL, "boot", str(img)], 40)
    return "FAILED" not in out and "Booting" in out, out


def get_oem_log():
    return run(["fastboot", "oem", "log"], 15)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--boot", required=True, type=Path)
    ap.add_argument("--cycles", type=int, default=1)
    ap.add_argument("--out", type=Path, default=Path("/tmp/k90-auto"))
    ap.add_argument("--timeout", type=int, default=150)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    img = args.boot.resolve()
    if not img.is_file():
        sys.exit(f"missing image: {img}")

    for cycle in range(1, args.cycles + 1):
        print(f"[cycle {cycle}] waiting for LK fastboot {LK_SERIAL} ...", flush=True)
        if not wait_for_serial(LK_SERIAL, 30):
            sys.exit(f"LK fastboot {LK_SERIAL} not found")
        ok, out = fastboot_boot(img)
        if not ok:
            print(out.strip())
            sys.exit("fastboot boot failed")
        print(f"[cycle {cycle}] booted {img.name}; waiting for next endpoint ...", flush=True)
        endpoint = wait_after_boot(args.timeout)
        print(f"[cycle {cycle}] next endpoint: {endpoint}", flush=True)
        if endpoint == LK_SERIAL:
            print(f"[cycle {cycle}] kernel panicked and auto-returned to LK fastboot; booting once more to read crash ring", flush=True)
            time.sleep(1.5)
            ok, out = fastboot_boot(img)
            if not ok:
                print(out.strip())
                sys.exit("second fastboot boot failed")
            endpoint = wait_after_boot(args.timeout)
            print(f"[cycle {cycle}] endpoint after second boot: {endpoint}", flush=True)
        if endpoint != UEFI_SERIAL:
            sys.exit(f"expected {UEFI_SERIAL}, got {endpoint}")
        log = get_oem_log()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        log_path = args.out / f"uefi-{stamp}.log"
        log_path.write_text(log)
        crash_lines = [l for l in log.splitlines() if "UNIXNU KERNEL PANIC" in l or "kernel crash log" in l or "panic" in l.lower()]
        print(f"[cycle {cycle}] saved {log_path} ({len(log)} bytes), crash markers: {len(crash_lines)}", flush=True)
        if crash_lines:
            crash_path = args.out / f"crash-{stamp}.log"
            crash_path.write_text(log)
            print(f"[cycle {cycle}] CRASH captured -> {crash_path}", flush=True)
            for line in crash_lines[:12]:
                print("  " + line)
        # Return to LK fastboot for the next cycle / inspection.
        run(["fastboot", "reboot-fastboot"], 10)
        if not wait_for_serial(LK_SERIAL, 30, must_vanish=True):
            print(f"[cycle {cycle}] did not return to LK fastboot; stopping", flush=True)
            break


if __name__ == "__main__":
    main()
