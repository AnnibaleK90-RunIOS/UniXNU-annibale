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

# The original com.apple.iokit.IOStorageFamily kext owns IOBlockStorageDevice at the
# prelinked addresses below (24B156 kernelcache). Bind the small set of C++ symbols
# NativeUfs imports to the original kext instead of compiling a second class copy.
data_bindings = {
    '__ZTV20IOBlockStorageDevice': 0xfffffff00838d518,
    '__ZN20IOBlockStorageDevice10gMetaClassE': 0xfffffff00b9f5c20,
}
function_bindings = {
    '__ZN20IOBlockStorageDeviceC2EPK11OSMetaClass': 0xfffffff00a35766c,
    '__ZN20IOBlockStorageDevice4initEP12OSDictionary': 0xfffffff00a35773c,
    '__ZNK20IOBlockStorageDevice11getPropertyEPK8OSSymbol': 0xfffffff00a3577d0,
    '__ZN20IOBlockStorageDevice13setPropertiesEP8OSObject': 0xfffffff00a3578cc,
    '__ZN20IOBlockStorageDevice11requestIdleEv': 0xfffffff00a357a3c,
    '__ZN20IOBlockStorageDevice7doUnmapEP26IOBlockStorageDeviceExtentjj': 0xfffffff00a357a4c,
    '__ZN20IOBlockStorageDevice13doSetPriorityEP26IOBlockStorageDeviceExtentjh': 0xfffffff00a357a5c,
    '__ZN20IOBlockStorageDevice20doGetProvisionStatusEyyPjP35IOBlockStorageProvisionDeviceExtenty': 0xfffffff00a357ab0,
}
asm = ['.text', '.p2align 2', '.globl __ZN20IOBlockStorageDeviceD2Ev', '__ZN20IOBlockStorageDeviceD2Ev:', '    b __ZN9IOServiceD2Ev']
for name, value in sorted(function_bindings.items()):
    asm += ['.p2align 2', f'.globl {name}', f'{name}:', f'    movz x16, #{value & 0xffff}', f'    movk x16, #{(value >> 16) & 0xffff}, lsl #16',
            f'    movk x16, #{(value >> 32) & 0xffff}, lsl #32', f'    movk x16, #{(value >> 48) & 0xffff}, lsl #48', '    br x16']
for name, value in sorted(data_bindings.items()):
    asm += [f'.globl {name}', f'.set {name}, {value:#x}']
assembly = out / 'original-bindings.S'
assembly.write_text('\n'.join(asm) + '\n')
obj_bindings = out / 'original-bindings.o'
subprocess.run(['/opt/unixnu-linux/llvm/bin/clang', '-target', 'arm64e-apple-ios17.0', '-c', str(assembly), '-o', str(obj_bindings)], check=True)
archive = out / 'libShengUfs.a'
archive.unlink(missing_ok=True)
subprocess.run(['/usr/bin/llvm-ar', 'rcs', str(archive), str(obj), str(obj_bindings)], check=True)
print(f'NativeUfs: {TRIPLE} object and archive built at {archive}')
