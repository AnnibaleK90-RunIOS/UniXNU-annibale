#!/usr/bin/env python3
"""Compile a device-local UniXNU C++ driver source into a component archive."""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('component')
parser.add_argument('source')
parser.add_argument('outname')
args = parser.parse_args()

tree = Path.cwd()
device = Path(__file__).resolve().parents[1]
component = device / 'drivers' / args.component
src = component / args.source
out = tree / 'build' / args.outname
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
        if '-xc++' in rec.get('arguments', []) and rec.get('file') and rec.get('output'):
            return rec
    raise SystemExit(f'{args.component}: no C++ compile record found')


if not src.is_file():
    raise SystemExit(f'{args.component}: missing source {src}')
record = load_record()
params = list(record['arguments'])
src_arg = record['file']
cmd = [params[0]]
i = 1
while i < len(params):
    value = params[i]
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
    '-c', '-o', str(out / (args.component + '.o')),
    '-I', str(component),
    '-I', str(tree / '.cache/xnu-work/osfmk'),
    str(src),
]
print(f'{args.component}: compiling component', flush=True)
result = subprocess.run(cmd, cwd=record['directory'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
(out / 'compile.log').write_text(result.stdout)
if result.returncode:
    raise SystemExit(result.stdout[-4000:])
ar = shutil.which('llvm-ar') or shutil.which('ar')
if not ar:
    raise SystemExit(f'{args.component}: no ar in PATH')
archive = out / ('lib' + args.component + '.a')
archive.unlink(missing_ok=True)
subprocess.run([ar, 'rcs', str(archive), str(out / (args.component + '.o'))], check=True)
print(f'{args.component}: archived {archive} ({archive.stat().st_size} bytes)')
