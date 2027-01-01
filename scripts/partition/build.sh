#!/bin/sh
# Build the static, libc-free ARM64 helper used by scripts/unixnu-partition.py.
set -eu
cd "$(dirname "$0")"
${CC:-clang} --target=aarch64-linux-gnu -ffreestanding -fno-builtin \
    -fno-stack-protector -nostdlib -static -fuse-ld=lld -O1 -Wall \
    -Wl,-e,_start -o f2fs-resize f2fs-resize.c
file f2fs-resize
