#!/usr/bin/env python3
"""Build the K90 display panel and backlight component archive."""
import json
import shutil
import subprocess
from pathlib import Path

tree = Path.cwd()
component = Path(__file__).resolve().parents[1]
device = component.parents[1]
out = tree / 'build/annibale-panel'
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
    raise SystemExit('AnnibalePanel: no C++ compile record found')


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
    '-I', str(device / 'drivers/HackiosPort/xnu/iokit/Kernel'),
    '-I', str(device / 'drivers/HackiosPort/xnu/bsd/sys'),
]
objs = []
for name in ('MiniIOMobileFramebuffer.cpp', 'MiniAppleARMBacklight.cpp'):
    obj = out / (Path(name).stem + '.o')
    cmd = base + includes + ['-c', '-o', str(obj), str(component / name)]
    print(f'AnnibalePanel: compiling {name}', flush=True)
    result = subprocess.run(cmd, cwd=record['directory'], stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    (out / (Path(name).stem + '.log')).write_text(result.stdout)
    if result.returncode:
        raise SystemExit(result.stdout[-6000:])
    objs.append(obj)

ar = shutil.which('llvm-ar') or shutil.which('ar')
if not ar:
    raise SystemExit('AnnibalePanel: no ar in PATH')
archive = out / 'libAnnibalePanel.a'
archive.unlink(missing_ok=True)
subprocess.run([ar, 'rcs', str(archive), *[str(o) for o in objs]], check=True)
print(f'AnnibalePanel: archived {archive} ({archive.stat().st_size} bytes)')
