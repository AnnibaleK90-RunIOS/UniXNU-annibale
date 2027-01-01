#!/usr/bin/env python3
"""Apply the remaining XNU-side integration hooks for the K90 hardware port.

All driver sources are built as UniXNU component archives.  This script only
applies the small XNU integration changes that cannot live in a component yet:
a vm_kern.h compatibility include, the AppleSMCUserClient sandbox exception,
and the post-devfs boot hook call.
"""
from pathlib import Path

device = Path(__file__).resolve().parents[1]
tree = Path.cwd()
work = tree / '.cache/xnu-work'

if not work.is_dir():
    raise SystemExit(f'HackiosGPU: XNU work tree missing: {work}')


def append_block(rel, marker, lines):
    p = work / rel
    text = p.read_text()
    block_marker = '# HackiOS K90 hardware port'
    if block_marker in text:
        text = text.split(block_marker, 1)[0].rstrip('\n') + '\n'
    if not lines:
        p.write_text(text)
        return
    block = '\n' + block_marker + '\n' + ''.join(line + '\n' for line in lines)
    p.write_text(text.rstrip('\n') + '\n' + block)


# The bsd support sources and IOKit support sources are built as the
# AnnibalePlatform component archive; clear any stale injected blocks.
append_block('bsd/conf/files', 'bsd/dev/annibale/annibale_gpu_dispatch.c', [])
append_block('iokit/conf/files', 'iokit/Kernel/MiniIOSurface.cpp', [])

# AppleSMCUserClient is a kernel-built replacement for AppleSMC.kext; the
# stock MACF/sandbox policy only knows the original kext and rejects powerd /
# thermalmonitord opening it.  Let that one class through on this device.
iouc = work / 'iokit/Kernel/IOUserClient.cpp'
iouc_text = iouc.read_text()
old_macf = ('else if (!native_sandbox_grant(service)\n'
            '\t\t\t    && 0 != mac_iokit_check_open(kauth_cred_get(), client, connect_type)) {')
new_macf = ('else if (!native_sandbox_grant(service)\n'
            '\t\t\t    && strcmp(client->getMetaClass()->getClassName(), "AppleSMCUserClient") != 0\n'
            '\t\t\t    && 0 != mac_iokit_check_open(kauth_cred_get(), client, connect_type)) {')
if 'AppleSMCUserClient") != 0\n' not in iouc_text:
    if old_macf not in iouc_text:
        raise SystemExit('HackiosGPU: MACF check pattern missing in IOUserClient.cpp')
    if '#include <libkern/libkern.h>' not in iouc_text:
        iouc_text = iouc_text.replace('#include <libkern/c++/OSKext.h>',
                                      '#include <libkern/libkern.h>\n#include <libkern/c++/OSKext.h>', 1)
    iouc_text = iouc_text.replace(old_macf, new_macf, 1)
old_sb = 'if (!filterPolicy) {\n\t\t\t\t\tres = gIOUCFilterCallbacks->io_filter_resolver(owningTask, client, connect_type, &filterPolicy);'
new_sb = ('if (!filterPolicy && strcmp(client->getMetaClass()->getClassName(), "AppleSMCUserClient") != 0) {\n'
          '\t\t\t\t\tres = gIOUCFilterCallbacks->io_filter_resolver(owningTask, client, connect_type, &filterPolicy);')
if old_sb in iouc_text:
    iouc_text = iouc_text.replace(old_sb, new_sb, 1)
elif 'AppleSMCUserClient") != 0) {\n\t\t\t\t\tres = gIOUCFilterCallbacks' not in iouc_text:
    raise SystemExit('HackiosGPU: sandbox filter pattern missing in IOUserClient.cpp')
iouc.write_text(iouc_text)

# The post-devfs platform boot call lives in
# patches/xnu/zzzzzzzzzzzzzzzzzzzzzz-annibale-platform-boot.patch.

print('HackiosGPU: applied AppleSMCUserClient sandbox exception')
