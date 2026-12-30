#!/usr/bin/env python3
"""Run the UniXNU RELEASE fileset reference builder on a Linux host.

The upstream builder passes no host make variables, so XNU's Makefiles fall
back to macOS sysctl and fail. Inject the host values through MAKEFLAGS.
"""
import os
import platform
import subprocess
import sys

from pathlib import Path
out = Path('build/xnu/fileset-reference/mach.release.bcm2837.unstripped.noctf')
if out.is_file() and not os.environ.get('UNIXNU_FORCE_FILESET_REFERENCE'):
    print(f'fileset reference: reusing existing {out}')
    raise SystemExit(0)

args = [sys.executable, 'scripts/build-fileset-release-reference.py', '--tree', '.', *sys.argv[1:]]
if platform.system() != 'Linux':
    raise SystemExit(subprocess.call(args))
pages = os.sysconf('SC_PHYS_PAGES') * os.sysconf('SC_PAGE_SIZE')
cpus = os.cpu_count() or 1
clt = os.environ.get('CLT_PREFIX', '/opt/unixnu-linux/CommandLineTools/usr')
overrides = (f'MEMORY_SIZE={pages} SYSCTL_HW_PHYSICALCPU={cpus} '
             f'SYSCTL_HW_LOGICALCPU={cpus} BUILD_DSYM=0 '
             f'HOST_CC={clt}/bin/xnu-host-cc MIGCOM={clt}/libexec/migcom '
             'TIGHTBEAMC=tightbeamc-not-supported')
flags = os.environ.get('MAKEFLAGS', '').strip()
if '--lto' in sys.argv[1:]:
    wrapper = Path(__file__).resolve().with_name('ld-lto-wrapper.sh')
    if wrapper.is_file() and 'LD=' not in flags.split():
        flags = f'{flags} LD={wrapper}'.strip()
os.environ['MAKEFLAGS'] = f'{flags} {overrides}'.strip()
os.execv(sys.executable, args)
