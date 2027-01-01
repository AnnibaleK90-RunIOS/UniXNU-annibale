#!/usr/bin/env python3
"""Build the K90 native IOHIDDevice input component into a UniXNU archive."""
import json
import shutil
import struct
import subprocess
from pathlib import Path

tree = Path.cwd()
component = Path(__file__).resolve().parents[1]
out = tree / 'build/annibale-input'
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
    raise SystemExit('AnnibaleInput: no C++ compile record found')


def load_c_record():
    candidates = sorted((objdir / 'bsd/DEVELOPMENT').glob('*.o.json'))
    for cand in candidates:
        try:
            rec, _ = json.JSONDecoder().raw_decode(cand.read_text())
        except Exception:
            continue
        if '-xc' in rec.get('arguments', []) and rec.get('file') and rec.get('output'):
            return rec
    raise SystemExit('AnnibaleInput: no C compile record found')


def find_hid_headers():
    candidates = [tree / 'refer/IOHIDFamily']
    feeds = tree / 'out/feeds'
    if feeds.is_dir():
        candidates.extend(sorted(feeds.glob('IOHIDFamily-*')))
    for candidate in candidates:
        if (candidate / 'IOHIDFamily/IOHIDDevice.h').is_file():
            return candidate
    raise SystemExit('AnnibaleInput: IOHIDFamily headers not found')


hid = find_hid_headers()
headers = out / 'headers'
for source, relative in ((hid / 'IOHIDFamily', 'IOKit/hid'),
                         (hid / 'IOHIDSystem/IOKit/hidsystem', 'IOKit/hidsystem')):
    if not source.is_dir():
        continue
    destination = headers / relative
    destination.mkdir(parents=True, exist_ok=True)
    for path in sorted(source.glob('*.h')):
        shutil.copyfile(path, destination / path.name)

# The Linux XNU build has no DriverKit SDK; the kernel IOHIDDevice declaration
# does not use the DriverKit-side class, so a guard-only header is sufficient.
driverkit = headers / 'HIDDriverKit'
driverkit.mkdir(parents=True, exist_ok=True)
(driverkit / 'IOHIDDevice.h').write_text(
    '#ifndef _HIDDRIVERKIT_IOHIDDEVICE_STUB_H\n'
    '#define _HIDDRIVERKIT_IOHIDDEVICE_STUB_H\n'
    '#endif\n')
graphics = headers / 'IOKit/graphics'
graphics.mkdir(parents=True, exist_ok=True)
(graphics / 'IOGraphicsTypes.h').write_text(
    '#ifndef _IOKIT_IOGRAPHICSTYPES_STUB_H\n'
    '#define _IOKIT_IOGRAPHICSTYPES_STUB_H\n'
    '#include <IOKit/IOTypes.h>\n'
    '#endif\n')
target = tree / 'scripts/linux/TargetConditionals.h'
if target.is_file():
    shutil.copyfile(target, headers / 'TargetConditionals.h')

record = load_record()
params = list(record['arguments'])
src_arg = record['file']
src = component / 'AnnibaleInput.cpp'
cmd = [params[0], '-DNATIVE_HID_SOURCE_API=1', '-I', str(headers)]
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
    if isinstance(value, str) and value.startswith('-W'):
        i += 1
        continue
    cmd.append(value)
    i += 1
cmd += [
    '-c', '-o', str(out / 'AnnibaleInput.o'),
    '-I', str(component),
    '-I', str(tree / '.cache/xnu-work/osfmk'),
    str(src),
]
print('AnnibaleInput: compiling component', flush=True)
result = subprocess.run(cmd, cwd=record['directory'], stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT, text=True)
(out / 'compile.log').write_text(result.stdout)
if result.returncode:
    raise SystemExit(result.stdout[-6000:])

device = component.parents[1]
overlay = device / 'drivers/HackiosPort/xnu'
private = out / 'headers'
for rel in ('bsd/sys', 'bsd/dev/annibale'):
    source_dir = overlay / rel
    destination = private / rel
    destination.mkdir(parents=True, exist_ok=True)
    for pattern in ('*.h', '*.inc'):
        for path in sorted(source_dir.glob(pattern)):
            shutil.copyfile(path, destination / path.name)
c_record = load_c_record()
c_params = list(c_record['arguments'])
c_src_arg = c_record['file']
c_base = [c_params[0]]
i = 1
while i < len(c_params):
    value = c_params[i]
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

c_objs = []
for name in ('annibale_input.c', 'annibale_goodix.c', 'annibale_buttons.c'):
    source = component / name
    obj = out / (Path(name).stem + '.o')
    c_cmd = c_base + [
        '-c', '-o', str(obj),
        '-I', str(private / 'bsd/dev/annibale'),
        '-I', str(private / 'bsd'),
        '-I', str(component),
        '-I', str(tree / '.cache/xnu-work/osfmk'),
        '-I', str(tree / '.cache/xnu-work/bsd'),
        '-I', str(tree / '.cache/xnu-work/bsd/dev/annibale'),
        '-I', str(device / 'drivers/HackiosPort/xnu/bsd'),
        '-I', str(device / 'drivers/HackiosPort/xnu/bsd/dev/annibale'),
        str(source),
    ]
    print(f'AnnibaleInput: compiling {name}', flush=True)
    result = subprocess.run(c_cmd, cwd=c_record['directory'], stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    (out / (Path(name).stem + '.c.log')).write_text(result.stdout)
    if result.returncode:
        raise SystemExit(result.stdout[-6000:])
    c_objs.append(obj)


def macho_sections(data):
    """Read arm64e Mach-O object sections and symbol table."""
    if struct.unpack_from('<I', data, 0)[0] != 0xfeedfacf:
        raise SystemExit('AnnibaleInput: input is not a Mach-O object')
    ncmds = struct.unpack_from('<I', data, 16)[0]
    at = 32
    sections, symtab = [], None
    for _ in range(ncmds):
        command, length = struct.unpack_from('<II', data, at)
        if command == 0x19:
            name, va, size, fileoff, filesize = struct.unpack_from(
                '<16s4Q', data, at + 8)
            nsects = struct.unpack_from('<I', data, at + 64)[0]
            for index in range(nsects):
                section_at = at + 72 + index * 80
                sectname, _, address, extent, offset = struct.unpack_from(
                    '<16s16sQQI', data, section_at)
                reloff, nreloc, flags = struct.unpack_from(
                    '<3I', data, section_at + 56)
                sections.append({
                    'segment': name.rstrip(b'\0').decode(),
                    'name': sectname.rstrip(b'\0').decode(),
                    'va': address, 'size': extent, 'offset': offset,
                    'reloff': reloff, 'nreloc': nreloc, 'flags': flags,
                    'command_offset': section_at,
                })
        elif command == 2:
            symtab = struct.unpack_from('<4I', data, at + 8)
        at += length
    if symtab is None:
        raise SystemExit('AnnibaleInput: Mach-O object has no symbol table')
    return sections, symtab


def macho_symbols(data, symtab):
    symoff, count, stroff, strsize = symtab
    strings = data[stroff:stroff + strsize]
    symbols = []
    for index in range(count):
        strx, kind, _, _, value = struct.unpack_from(
            '<IBBHQ', data, symoff + index * 16)
        end = strings.find(b'\0', strx)
        if strx >= strsize or end < 0:
            raise SystemExit('AnnibaleInput: bad symbol name')
        symbols.append((strings[strx:end].decode(), kind, value))
    return symbols


def section_of(sections, name, address, size=1):
    for section in sections:
        if (section['name'] == name and
                section['va'] <= address and address + size <= section['va'] + section['size']):
            return section
    raise SystemExit(f'AnnibaleInput: no {name} section for {address:#x}')


object_path = out / 'AnnibaleInput.o'
object_data = object_path.read_bytes()
sections, symtab = macho_sections(object_data)
symbols = macho_symbols(object_data, symtab)
vtable = next((value for name, _, value in symbols if name == '__ZTV13AnnibaleInput'), None)
if vtable is None:
    raise SystemExit('AnnibaleInput: compiled object has no vtable')
vtable_section = section_of(sections, '__const', vtable)
relocations = {}
for index in range(vtable_section['nreloc']):
    offset, info = struct.unpack_from(
        '<2I', object_data, vtable_section['reloff'] + index * 8)
    # arm64e vtable entries use ARM64_RELOC_AUTHENTICATED_POINTER (11).
    if (info >> 27 & 1) and (info >> 28) in (0, 11) and (info >> 25 & 3) == 3:
        relocations[vtable_section['va'] + offset] = symbols[info & 0xffffff][0]
slot_names = [relocations.get(vtable + 16 + i * 8) for i in range(207)]
if not all(slot_names):
    missing = [i for i, name in enumerate(slot_names) if not name]
    raise SystemExit(f'AnnibaleInput: incomplete vtable slots {missing[:8]}')
owned = [i for i, name in enumerate(slot_names) if '13AnnibaleInput' in name]
if owned != [0, 1, 7, 14, 86, 87, 111, 171, 173, 180]:
    raise SystemExit(f'AnnibaleInput: unexpected overridden slots {owned}')

abi_path = component / 'IOHIDDevice-24B156-v54.json'
abi = json.loads(abi_path.read_text())
abi_slots = {int(slot['slot']): int(slot['linked'], 16) for slot in abi['slots']}
if len(abi_slots) != 207:
    raise SystemExit('AnnibaleInput: ABI record is not a 207-slot IOHIDDevice')
function_bindings = {
    '__ZN11IOHIDDeviceC2EPK11OSMetaClass': int(abi['constructor']['linked'], 16),
    '__ZN11IOHIDDeviceD2Ev': int(abi['base_destructor']['linked'], 16),
}
for slot, name in enumerate(slot_names):
    if '11IOHIDDevice' in name:
        function_bindings[name] = abi_slots[slot]
data_bindings = {
    '__ZN11IOHIDDevice10gMetaClassE': int(abi['meta_class_linked'], 16),
    '__ZTV11IOHIDDevice': int(abi['vtable_linked'], 16),
}
undefined_hid = {
    name for name, kind, _ in symbols
    if (kind & 0x0e) == 0 and '11IOHIDDevice' in name
}
expected = set(function_bindings) | set(data_bindings)
if undefined_hid != expected:
    raise SystemExit(
        f'AnnibaleInput: IOHIDDevice imports differ: missing={sorted(expected - undefined_hid)}, '
        f'extra={sorted(undefined_hid - expected)}')
for name, address in function_bindings.items():
    if abs(address - 0xfffffff007004000) >= 0x8000000:
        raise SystemExit(f'AnnibaleInput: {name} outside the native branch range')

stub_asm = out / 'original-stubs.S'
address_asm = out / 'original-addresses.S'
lines = ['.text', '.p2align 2', '']
for name in sorted(function_bindings):
    lines += [f'.globl {name}', f'{name}:', '\tbti c', f'\tb {name}.original', '']
stub_asm.write_text('\n'.join(lines))
lines = []
for name, address in sorted(function_bindings.items()):
    lines += [f'.globl {name}.original', f'.set {name}.original, {address:#x}']
for name, address in sorted(data_bindings.items()):
    lines += [f'.globl {name}', f'.set {name}, {address:#x}']
address_asm.write_text('\n'.join(lines) + '\n')

# Remove the automatic constructor pointer from __DATA,__mod_init_func: the
# kernel link would call AnnibaleInput::gMetaClass's initializer too early.
# annibale_input_hid_start calls the same function after IOHIDFamily is ready.
late = bytearray(object_data)
for section in sections:
    if section['name'] == '__mod_init_func':
        struct.pack_into('<Q', late, section['command_offset'] + 40, 0)
        struct.pack_into('<3I', late, section['command_offset'] + 48, 0, 0, 0)
        struct.pack_into('<I', late, section['command_offset'] + 64, 0)
        struct.pack_into('<I', late, section['command_offset'] + 60, 0)
init_name = '__GLOBAL__sub_I_AnnibaleInput.cpp'
symoff, count = symtab[0], symtab[1]
found = False
for index in range(count):
    strx, kind = struct.unpack_from('<IB', object_data, symoff + index * 16)
    name = object_data[symtab[2] + strx:object_data.index(b'\0', symtab[2] + strx)].decode()
    if name == init_name:
        late[symoff + index * 16 + 4] = kind | 1
        found = True
if not found:
    raise SystemExit('AnnibaleInput: no metaclass initializer')
late_path = out / 'AnnibaleInput.late.o'
late_path.write_bytes(late)

def text_bytes(data):
    section, = [s for s in macho_sections(data)[0] if s['name'] == '__text']
    return data[section['offset']:section['offset'] + section['size']]
if text_bytes(object_data) != text_bytes(bytes(late)):
    raise SystemExit('AnnibaleInput: delaying metaclass registration changed code')

triple = next((arg for arg in params if arg.startswith('--target=')),
              '--target=arm64e-apple-ios27.2')
for assembly, output in ((stub_asm, out / 'original-stubs.o'),
                         (address_asm, out / 'original-addresses.o')):
    subprocess.run([params[0], triple, '-c', str(assembly), '-o', str(output)], check=True)
ar = shutil.which('llvm-ar') or shutil.which('ar')
if not ar:
    raise SystemExit('AnnibaleInput: no ar in PATH')
archive = out / 'libAnnibaleInput.a'
archive.unlink(missing_ok=True)
subprocess.run([ar, 'rcs', str(archive), str(late_path),
                str(out / 'original-stubs.o'), str(out / 'original-addresses.o'), *map(str, c_objs)], check=True)
(out / 'bindings.json').write_text(json.dumps({
    'functions': {k: hex(v) for k, v in sorted(function_bindings.items())},
    'data': {k: hex(v) for k, v in sorted(data_bindings.items())},
}, indent=2) + '\n')
print(f'AnnibaleInput: bound {len(function_bindings)} functions and '
      f'{len(data_bindings)} data symbols')
print(f'AnnibaleInput: archived {archive} ({archive.stat().st_size} bytes)')
