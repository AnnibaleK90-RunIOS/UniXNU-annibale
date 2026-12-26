#!/usr/bin/env python3
"""K90 UniXNU unattended panic-capture loop.

Cycle:
  1. Wait for LK fastboot (35a6698b) and `fastboot boot` the image.
  2. If UEFI fastboot (K90UEFI01) appears, it means the previous run left a
     panic record / crash ring and the UEFI menu is waiting for the host.
     Read `oem log`, save it, then send `oem continue` so UEFI starts the kernel.
  3. The kernel writes a panic record and resets itself back to LK fastboot.
  4. Repeat.

The only manual action needed once is getting the device to LK fastboot the
first time; after that the loop is host-driven.
"""
import argparse, re, subprocess, sys, time
from pathlib import Path

LK_SERIAL = "35a6698b"
UEFI_SERIAL = "K90UEFI01"


def run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.stdout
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
    while time.time() < end:
        devs = fastboot_devices()
        if must_vanish and not vanished:
            if serial not in devs:
                vanished = True
            time.sleep(poll)
            continue
        if serial in devs and vanished:
            return True
        time.sleep(poll)
    return False


def wait_after_boot(timeout=180):
    """Wait until the LK/UEFI endpoint disappears, then report the next one."""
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
    return run(["fastboot", "oem", "log"], 20)


def send_continue():
    out = run(["fastboot", "oem", "continue"], 15)
    return "OKAY" in out or "Finished" in out, out


def parse_panic(log):
    lines = log.splitlines()
    hits = []
    for i, l in enumerate(lines):
        if "kernel panic record" in l or "UNIXNU KERNEL PANIC" in l or "T733 PANIC" in l:
            hits.append(i)
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--boot", required=True, type=Path)
    ap.add_argument("--cycles", type=int, default=0, help="0 = run forever")
    ap.add_argument("--out", type=Path, default=Path("/tmp/k90-auto"))
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    img = args.boot.resolve()
    if not img.is_file():
        sys.exit(f"missing image: {img}")

    cycle = 0
    while args.cycles == 0 or cycle < args.cycles:
        cycle += 1
        print(f"[cycle {cycle}] waiting for LK fastboot {LK_SERIAL} ...", flush=True)
        if not wait_for_serial(LK_SERIAL, 60):
            sys.exit(f"LK fastboot {LK_SERIAL} not found")
        ok, out = fastboot_boot(img)
        if not ok:
            print(out.strip())
            sys.exit("fastboot boot failed")
        print(f"[cycle {cycle}] booted {img.name}; waiting for endpoint ...", flush=True)
        endpoint = wait_after_boot(args.timeout)
        print(f"[cycle {cycle}] next endpoint: {endpoint}", flush=True)
        if endpoint is None:
            sys.exit("timeout waiting for endpoint")
        if endpoint == LK_SERIAL:
            # Kernel ran and reset itself; nothing to read this trip.
            print(f"[cycle {cycle}] kernel auto-reset; next boot will expose the panic record", flush=True)
            continue
        # UEFI menu is waiting with a panic record / crash ring.
        log = get_oem_log()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        log_path = args.out / f"uefi-{stamp}.log"
        log_path.write_text(log)
        hits = parse_panic(log)
        print(f"[cycle {cycle}] saved {log_path} ({len(log)} bytes), panic markers: {len(hits)}", flush=True)
        for i in hits[:6]:
            for line in log.splitlines()[i:i + 8]:
                print("  " + line)
        ok, out = send_continue()
        if not ok:
            print(out.strip())
            sys.exit("oem continue failed")
        print(f"[cycle {cycle}] sent oem continue; kernel running", flush=True)


if __name__ == "__main__":
    main()
