#!/usr/bin/env python3
"""Build the K90 battery gauge/charger core as a UniXNU component archive."""
import json
import shutil
import subprocess
from pathlib import Path

tree = Path.cwd()
component = Path(__file__).resolve().parents[1]
out = tree / 'build/annibale-battery-core'
out.mkdir(parents=True, exist_ok=True)
objdir = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837'


def load_record():
    candidates = sorted((objdir / 'bsd/DEVELOPMENT').glob('*.o.json'))
    for cand in candidates:
        try:
            rec, _ = json.JSONDecoder().raw_decode(cand.read_text())
        except Exception:
            continue
        args = rec.get('arguments', [])
        if '-xc' in args and rec.get('file') and rec.get('output'):
            return rec
    raise SystemExit('AnnibaleBatteryCore: no C compile record found')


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


def compile_one(source, obj):
    cmd = base + [
        '-c', '-o', str(obj),
        '-I', str(component),
        '-I', str(tree / '.cache/xnu-work/osfmk'),
        '-I', str(component.parent / 'HackiosPort/xnu/bsd'),
        str(source),
    ]
    print(f'AnnibaleBatteryCore: compiling {source.name}', flush=True)
    result = subprocess.run(cmd, cwd=record['directory'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    (out / (source.stem + '.log')).write_text(result.stdout)
    if result.returncode:
        raise SystemExit(result.stdout[-4000:])


objs = []
for name in ('annibale_battery.c', 'AnnibaleBatterySupport.c'):
    obj = out / (Path(name).stem + '.o')
    compile_one(component / name, obj)
    objs.append(obj)

ar = shutil.which('llvm-ar') or shutil.which('ar')
if not ar:
    raise SystemExit('AnnibaleBatteryCore: no ar in PATH')
archive = out / 'libAnnibaleBatteryCore.a'
archive.unlink(missing_ok=True)
subprocess.run([ar, 'rcs', str(archive), *map(str, objs)], check=True)
print(f'AnnibaleBatteryCore: archived {archive} ({archive.stat().st_size} bytes)')
