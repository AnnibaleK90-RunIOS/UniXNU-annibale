#!/usr/bin/env python3
"""Build the SM8750 NativeUfs block driver against the local XNU compile record.

Source is the Pagani NativeUfs implementation (read-only UFS root windows),
vendored in drivers/NativeUfs with the SM8750 platform headers. The archive
path matches what XNU_NATIVE_UFS links in the kernel baseline script.
"""
import json
import subprocess
import sys
from pathlib import Path

DEVICE = Path(__file__).resolve().parents[1]
TREE = Path.cwd()
ROOT = TREE
sys.path.insert(0, str(ROOT / 'scripts'))
from kernel_target import TRIPLE  # noqa: E402

parser_recipe = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
if not parser_recipe.is_file():
    raise SystemExit(f'compile record missing: {parser_recipe}')
record = json.loads(parser_recipe.read_text().strip().rstrip(','))
source = DEVICE / 'drivers/NativeUfs/NativeUfs.cpp'
if not source.is_file():
    raise SystemExit(f'NativeUfs source missing: {source}')

out = ROOT / 'build/sheng-ufs'
out.mkdir(parents=True, exist_ok=True)
obj = out / 'NativeUfs.o'
arguments = record['arguments']
command = []
index = 0
while index < len(arguments):
    value = arguments[index]
    if value == record['file']:
        command.append(str(source))
    elif value == '-o':
        command.extend(['-o', str(obj)])
        index += 1
    elif value == '-Xclang' and arguments[index + 1].startswith('-W'):
        index += 1
    elif not value.startswith('-W'):
        command.append(value)
    index += 1
command += [
    '-Wno-unused-function', '-Wno-unused-parameter', '-Wno-sign-conversion',
    '-I', str(ROOT / 'build/storage-abi/include'),
    '-I', str(DEVICE / 'drivers/NativeUfs'),
    '-I', str(ROOT / '.cache/xnu-work/osfmk'),
    '-DNATIVE_UFS_SM8750=1',
    '-DUFS_ROOT_PARTITION="darwin"',
    '-DNATIVE_UFS_READ_ONLY=1',
    '-DNATIVE_UFS_LOG_WRITES=1',
    '-mgeneral-regs-only',
]
(out / 'compile-command.json').write_text(json.dumps(command, indent=2) + '\n')
result = subprocess.run(command, cwd=record['directory'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
(out / 'compile.log').write_text(result.stdout)
if result.returncode:
    raise SystemExit(result.stdout[-5000:])

# Provide the public IOBlockStorageDevice base class from IOStorageFamily source so the
# block driver's C++ vtable/metaclass references resolve inside the kernel.
block_obj = out / 'IOBlockStorageDevice.o'
block_command = list(command)
block_command = [str(ROOT / 'refer/IOStorageFamily/IOBlockStorageDevice.cpp') if x == str(source) else str(block_obj) if x == str(obj) else x for x in block_command]
block_command += ['-I', str(ROOT / 'refer/IOStorageFamily'), '-Wno-error']
block_result = subprocess.run(block_command, cwd=record['directory'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
(out / 'compile-IOBlockStorageDevice.log').write_text(block_result.stdout)
if block_result.returncode:
    raise SystemExit(block_result.stdout[-5000:])

archive = out / 'libShengUfs.a'
archive.unlink(missing_ok=True)
subprocess.run(['/usr/bin/llvm-ar', 'rcs', str(archive), str(obj), str(block_obj)], check=True)
print(f'NativeUfs: {TRIPLE} object and archive built at {archive}')
