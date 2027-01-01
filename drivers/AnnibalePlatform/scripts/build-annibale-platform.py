#!/usr/bin/env python3
"""Build the K90 platform support component archive (IOSurface/scaler/JPEG/boot hook)."""
import json
import shutil
import subprocess
from pathlib import Path

tree = Path.cwd()
component = Path(__file__).resolve().parents[1]
device = component.parents[1]
out = tree / 'build/annibale-platform'
out.mkdir(parents=True, exist_ok=True)
objdir = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837'


def load_record():
    candidates = sorted(objdir.glob('iokit/DEVELOPMENT/*.cpo.json'))
    candidates += sorted(objdir.glob('osfmk/DEVELOPMENT/*.cpo.json'))
    for cand in candidates:
        try:
            rec, _ = json.JSONDecoder().raw_decode(cand.read_text())
        except Exception:
            continue
        args = rec.get('arguments', [])
        if '-xc++' in args and rec.get('file') and rec.get('output'):
            return rec
    raise SystemExit('AnnibalePlatform: no C++ compile record found')


record = load_record()
args = list(record['arguments'])
src_arg = record['file']
base = [args[0]]
i = 1
while i < len(args):
    value = args[i]
    if value == src_arg:
        i += 1
        continue
    if value == '-o':
        i += 2
        continue
    if value.startswith('-Werror'):
        i += 1
        continue
    base.append(value)
    i += 1
base = [a for a in base if not (isinstance(a, str) and a.startswith('-W'))]

includes = [
    '-I', str(component),
    '-I', str(tree / '.cache/xnu-work/osfmk'),
    '-I', str(tree / '.cache/xnu-work/iokit'),
    '-I', str(tree / '.cache/xnu-work/bsd'),
    '-I', str(component),
    '-I', str(component / 'bsd'),
    '-I', str(component / 'bsd/sys'),
]

SOURCES = ['MiniIOSurface.cpp', 'MiniM2Scaler.cpp', 'MiniAppleJPEG.cpp', 'hackios_port_boot.cpp']
objs = []
for name in SOURCES:
    obj = out / (Path(name).stem + '.o')
    cmd = base + includes + ['-c', '-o', str(obj), str(component / name)]
    print(f'AnnibalePlatform: compiling {name}', flush=True)
    result = subprocess.run(cmd, cwd=record['directory'], stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    (out / (Path(name).stem + '.log')).write_text(result.stdout)
    if result.returncode:
        raise SystemExit(result.stdout[-6000:])
    objs.append(obj)

# BSD kernel support sources: platform buses, GPIO, sensors, NFC, haptics and
# the legacy hardware-port helpers.  They use the normal bsd C compile flags.
C_SOURCES = [
    'annibale_gpu_dispatch.c', 'annibale_rpmh.c', 'annibale_apps_smmu.c',
    'annibale_llcc.c', 'annibale_spmi_adc5.c', 'annibale_battery_state.c',
    'annibale_wake_pin.c', 'annibale_nfc.c', 'annibale_haptic.c',
    'annibale_torch.c', 'annibale_sensors.c', 'annibale_fp.c',
    'hackios_port_support.c',
]
candidates = sorted(objdir.glob('bsd/DEVELOPMENT/*.o.json'))
c_record = None
for cand in candidates:
    try:
        rec, _ = json.JSONDecoder().raw_decode(cand.read_text())
    except Exception:
        continue
    if '-xc' in rec.get('arguments', []) and rec.get('file') and rec.get('output'):
        c_record = rec
        break
if c_record is None:
    raise SystemExit('AnnibalePlatform: no C compile record found')
c_args = list(c_record['arguments'])
c_src_arg = c_record['file']
c_base = [c_args[0]]
i = 1
while i < len(c_args):
    value = c_args[i]
    if value == c_src_arg:
        i += 1
        continue
    if value == '-o':
        i += 2
        continue
    if value.startswith('-Werror'):
        i += 1
        continue
    if isinstance(value, str) and value.startswith('-W'):
        i += 1
        continue
    c_base.append(value)
    i += 1
c_includes = [
    '-I', str(component / 'bsd'),
    '-I', str(component / 'bsd/sys'),
    '-I', str(component / 'bsd/dev'),
    '-I', str(component / 'bsd/dev/annibale'),
    '-I', str(device / 'drivers/Adreno830/adreno8'),
    '-I', str(tree / '.cache/xnu-work/osfmk'),
    '-I', str(tree / '.cache/xnu-work/bsd'),
]
for name in C_SOURCES:
    obj = out / (Path(name).stem + '.o')
    cmd = c_base + c_includes + ['-c', '-o', str(obj), str(component / 'bsd' / name)]
    print(f'AnnibalePlatform: compiling {name}', flush=True)
    result = subprocess.run(cmd, cwd=c_record['directory'], stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    (out / (Path(name).stem + '.log')).write_text(result.stdout)
    if result.returncode:
        raise SystemExit(result.stdout[-6000:])
    objs.append(obj)

ar = shutil.which('llvm-ar') or shutil.which('ar')
if not ar:
    raise SystemExit('AnnibalePlatform: no ar in PATH')
archive = out / 'libAnnibalePlatform.a'
archive.unlink(missing_ok=True)
subprocess.run([ar, 'rcs', str(archive), *[str(o) for o in objs]], check=True)
print(f'AnnibalePlatform: archived {archive} ({archive.stat().st_size} bytes)')
