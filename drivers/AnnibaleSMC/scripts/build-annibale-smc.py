#!/usr/bin/env python3
"""Build the K90 AppleSMC service as a UniXNU driver component archive."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

tree = Path.cwd()
component = Path(__file__).resolve().parents[1]
out = tree / 'build/annibale-smc'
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
    raise SystemExit('AnnibaleSMC: no C++ compile record found')


record = load_record()
args = list(record['arguments'])
src_arg = record['file']
cmd = [args[0]]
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
    cmd.append(value)
    i += 1
cmd = [a for a in cmd if not (isinstance(a, str) and a.startswith('-W'))]
cmd += [
    '-c', '-o', str(out / 'AnnibaleSMC.o'),
    '-I', str(component),
    '-I', str(tree / '.cache/xnu-work/osfmk'),
    str(component / 'AnnibaleSMC.cpp'),
]
print('AnnibaleSMC: compiling component', flush=True)
result = subprocess.run(cmd, cwd=record['directory'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
(out / 'compile.log').write_text(result.stdout)
if result.returncode:
    raise SystemExit(result.stdout[-4000:])
ar = shutil.which('llvm-ar') or shutil.which('ar')
if not ar:
    raise SystemExit('AnnibaleSMC: no ar in PATH')
archive = out / 'libAnnibaleSMC.a'
archive.unlink(missing_ok=True)
subprocess.run([ar, 'rcs', str(archive), str(out / 'AnnibaleSMC.o')], check=True)
print(f'AnnibaleSMC: archived {archive} ({archive.stat().st_size} bytes)')
