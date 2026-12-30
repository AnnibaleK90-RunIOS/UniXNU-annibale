#!/usr/bin/env python3
"""Build AppleKeyStoreState (NativeKeyStoreEvents.cpp) and the K90 board probe
(annibale_keystore.cpp) with the XNU C++ compile record, stage the class
constructor as a callable function, and archive them for force_load."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

tree = Path.cwd()
device = Path(__file__).resolve().parents[1]
work = tree / '.cache/xnu-work'
out = tree / 'build/annibale-keystore'
out.mkdir(parents=True, exist_ok=True)
objdir = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837'


def load_record():
    candidates = sorted(objdir.glob('iokit/DEVELOPMENT/*.cpo.json'))
    candidates += sorted(objdir.glob('osfmk/DEVELOPMENT/*.cpo.json'))
    for cand in candidates:
        try:
            text = cand.read_text()
            rec, _ = json.JSONDecoder().raw_decode(text)
        except Exception:
            continue
        args = rec.get('arguments', [])
        if '-xc++' in args and rec.get('file') and rec.get('output'):
            return rec
    raise SystemExit('annibale-keystore: no C++ compile record found')


record = load_record()
args = list(record['arguments'])
clang = args[0]
src_arg = record['file']
out_arg = record['output']


def template(src, dst, asm=False):
    if str(src).endswith('.s'):
        return [clang, '-target', 'arm64e-apple-ios27.2', '-c', str(src), '-o', str(dst)]
    cmd = [clang]
    assembler = False
    i = 1
    while i < len(args):
        a = args[i]
        if a == src_arg:
            i += 1
            continue
        if a == '-o':
            i += 2
            continue
        if a in ('-c', '-S'):
            i += 1
            continue
        if a.startswith('-Werror'):
            i += 1
            continue
        if a == '-xc++':
            if assembler:
                cmd += ['-x', 'assembler']
            else:
                cmd.append(a)
            i += 1
            continue
        cmd.append(a)
        i += 1
    cmd += ['-S' if asm else '-c', '-o', str(dst), str(src)]
    return cmd


def run(cmd):
    print('+', ' '.join(cmd[:6]), '...', flush=True)
    subprocess.run(cmd, cwd=record['directory'], check=True)


# 1. AppleKeyStoreState: compile to assembly so the class constructor can be
#    moved out of __mod_init_func and made callable from the board probe.
ks_src = tree / 'drivers/AppleKeyStoreState/NativeKeyStoreEvents.cpp'
if not ks_src.is_file():
    raise SystemExit(f'annibale-keystore: missing {ks_src}')
sym = '__GLOBAL__sub_I_NativeKeyStoreEvents.cpp'
raw_s = out / 'NativeKeyStoreEvents.s'
late_s = out / 'NativeKeyStoreEvents.late.s'
run(template(ks_src, raw_s, asm=True))
out_lines = []
in_mod_init = False
removed = 0
globalized = 0
for line in raw_s.read_text().splitlines():
    st = line.strip()
    if st.startswith('.section') and '__mod_init_func' in st:
        in_mod_init = True
        continue
    if in_mod_init:
        if st.startswith(('.section', '.subsections_via_symbols', '.text', '.data', '.const', '.zerofill')):
            in_mod_init = False
        else:
            if sym in st:
                removed += 1
            continue
    if st.startswith(sym + ':'):
        out_lines.append('\t.globl\t' + sym)
        globalized += 1
    out_lines.append(line)
if removed < 1 or globalized != 1:
    raise SystemExit(f'annibale-keystore: late-init staging failed removed={removed} globalized={globalized}')
late_s.write_text('\n'.join(out_lines) + '\n')
ks_obj = out / 'NativeKeyStoreEvents.o'
run(template(late_s, ks_obj, asm=False))

# 2. Board probe.
probe_src = device / 'drivers/AnnibaleKeyStore/annibale_keystore.cpp'
probe_obj = out / 'annibale_keystore.o'
run(template(probe_src, probe_obj, asm=False))

# 3. Archive.
ar = shutil.which('llvm-ar') or shutil.which('ar')
if not ar:
    raise SystemExit('annibale-keystore: no ar in PATH')
archive = out / 'libAnnibaleKeyStore.a'
archive.unlink(missing_ok=True)
run([ar, 'rcs', str(archive), str(ks_obj), str(probe_obj)])
print(f'annibale-keystore: archived {archive} ({archive.stat().st_size} bytes)')
