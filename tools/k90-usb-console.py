#!/usr/bin/env python3
"""Read the K90 NativeUsbDebug CDC-ACM bulk stream over USB (no cdc_acm driver needed)."""
import argparse
import sys
import time

import usb.core
import usb.util

VID = 0x1209
PID = 0x0001
EP_IN = 0x81

def open_device():
    dev = usb.core.find(idVendor=VID, idProduct=PID)
    if dev is None:
        print('K90 USB debug device 1209:0001 not found; waiting', file=sys.stderr)
        return None
    # The host cdc_acm/cdc_ether drivers attach immediately; detach before
    # claiming the interfaces (set_configuration fails with EBUSY otherwise).
    for intf in (0, 1, 2, 3):
        try:
            if dev.is_kernel_driver_active(intf):
                dev.detach_kernel_driver(intf)
        except (usb.core.USBError, NotImplementedError):
            pass
    try:
        dev.set_configuration(1)
    except usb.core.USBError:
        pass
    usb.util.claim_interface(dev, 0)
    usb.util.claim_interface(dev, 1)
    # 115200 8N1; then DTR | RTS (the debug driver gates transmit on DTR).
    dev.ctrl_transfer(0x21, 0x20, 0, 0, b'\xc2\x01\x00\x00\x00\x08\x00')
    dev.ctrl_transfer(0x21, 0x22, 0x0003, 0, None)
    return dev

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--output', default='-', help='raw output file or - for stdout')
    ap.add_argument('--seconds', type=float, default=0, help='stop after N seconds (0 = forever)')
    args = ap.parse_args()
    out = sys.stdout.buffer if args.output == '-' else open(args.output, 'wb')
    deadline = time.time() + args.seconds if args.seconds else None
    dev = None
    while True:
        if deadline and time.time() > deadline:
            break
        if dev is None:
            try:
                dev = open_device()
                if dev is None:
                    time.sleep(0.5)
                    continue
                print('K90 USB debug device opened', file=sys.stderr)
            except Exception as exc:
                print(f'open failed: {exc}', file=sys.stderr)
                time.sleep(0.5)
                continue
        try:
            data = dev.read(EP_IN, 4096, timeout=1000)
            if data:
                out.write(bytes(data))
                out.flush()
        except usb.core.USBTimeoutError:
            continue
        except usb.core.USBError as exc:
            print(f'USB error: {exc}', file=sys.stderr)
            try:
                usb.util.dispose_resources(dev)
            except Exception:
                pass
            dev = None
            time.sleep(0.5)
    if out is not sys.stdout.buffer:
        out.close()

if __name__ == '__main__':
    main()
