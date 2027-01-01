#!/usr/bin/env python3
"""Plan and carve a UniXNU partition from the end of Android userdata on K90.

The tool keeps the HackiOS K90 execution model: in one rooted Android session it
shrinks the mounted F2FS through F2FS_IOC_RESIZE_FS, then writes the two GPT
copies.  Unlike the HackiOS script it creates one Linux filesystem partition
named ``unixnu`` and accepts an arbitrary size in whole MiB increments.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import struct
import subprocess
import sys
import uuid
import zlib
from decimal import Decimal, InvalidOperation
from pathlib import Path

SECTOR = 4096
MIB = 1 << 20
GIB = 1 << 30
GPT_BLOCKS = 8
F2FS_MAGIC = 0xF2F52010
F2FS_SEGMENT_BLOCKS = 512
LINUX_DATA = uuid.UUID('0fc63daf-8483-4772-8e79-3d69d8477de4')
UNIXNU_NAME = 'unixnu'
SCHEMA = 1


class PartitionError(Exception):
    """An input or device condition cannot be changed safely."""


def require(condition, message):
    if not condition:
        raise PartitionError(message)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_path(path):
    return sha256_bytes(Path(path).read_bytes())


def size_bytes_from_args(args):
    if args.size_gib is not None and args.size_mib is not None:
        raise PartitionError('use either --size-gib or --size-mib, not both')
    if args.size_mib is not None:
        try:
            mib = int(args.size_mib)
        except ValueError as exc:
            raise PartitionError('--size-mib must be a positive integer') from exc
        require(mib > 0, '--size-mib must be a positive integer')
        return mib * MIB
    if args.size_gib is None:
        raise PartitionError('one of --size-gib or --size-mib is required')
    try:
        value = Decimal(args.size_gib)
    except InvalidOperation as exc:
        raise PartitionError('invalid --size-gib value') from exc
    require(value.is_finite() and value > 0, '--size-gib must be positive')
    amount = value * GIB
    require(amount == amount.to_integral_value(), 'size must be a whole number of bytes')
    size = int(amount)
    require(size % MIB == 0, 'size must be a whole number of MiB')
    require(size < (1 << 63), 'size is too large')
    return size


def header_of(block, lba, total):
    require(len(block) == SECTOR, 'short GPT header sector')
    values = struct.unpack_from('<8sIIIIQQQQ16sQIII', block)
    sig, version, length, crc, reserved, here, other, first, last, disk_guid, table_lba, count, width, table_crc = values
    require(sig == b'EFI PART' and version == 0x10000 and length == 92 and reserved == 0,
            'unsupported GPT header')
    checked = bytearray(block[:length])
    struct.pack_into('<I', checked, 16, 0)
    require(zlib.crc32(checked) & 0xFFFFFFFF == crc, 'GPT header CRC mismatch')
    require(here == lba and other == (total - 1 if lba == 1 else 1), 'GPT disk geometry mismatch')
    require(width == 128 and 1 <= count <= 4096, 'unsupported GPT entry geometry')
    table_blocks = (max(16384, count * width) + SECTOR - 1) // SECTOR
    expected_table = 2 if lba == 1 else total - 1 - table_blocks
    require(table_lba == expected_table, 'non-contiguous GPT entry table')
    require(2 + table_blocks <= first <= last < total - 1 - table_blocks,
            'GPT usable range overlaps metadata')
    require(disk_guid != bytes(16), 'missing GPT disk GUID')
    return dict(length=length, first=first, last=last, disk_guid=disk_guid, table=table_lba,
                count=count, width=width, table_blocks=table_blocks, table_crc=table_crc)


def seal_region(region, header_offset, table):
    length = 92
    struct.pack_into('<I', region, header_offset + 88, zlib.crc32(table) & 0xFFFFFFFF)
    struct.pack_into('<I', region, header_offset + 16, 0)
    crc = zlib.crc32(region[header_offset:header_offset + length]) & 0xFFFFFFFF
    struct.pack_into('<I', region, header_offset + 16, crc)


def parse_table(raw, h):
    require(len(raw) == h['count'] * h['width'], 'short GPT entry table')
    require(zlib.crc32(raw) & 0xFFFFFFFF == h['table_crc'], 'GPT entry table CRC mismatch')
    slots = []
    used = []
    for i in range(h['count']):
        e = raw[i * h['width']:(i + 1) * h['width']]
        if e[:16] == bytes(16):
            require(e == bytes(h['width']), 'nonzero unused GPT entry')
            slots.append(dict(used=False, raw=e))
            continue
        start, end, attrs = struct.unpack_from('<QQQ', e, 32)
        require(h['first'] <= start <= end <= h['last'], 'partition outside GPT usable range')
        require(e[16:32] != bytes(16), 'missing partition GUID')
        try:
            name = e[56:128].decode('utf-16le').split('\0', 1)[0]
        except UnicodeDecodeError as exc:
            raise PartitionError('invalid partition name') from exc
        p = dict(used=True, index=i + 1, type=uuid.UUID(bytes_le=e[:16]),
                 guid=uuid.UUID(bytes_le=e[16:32]), start=start, end=end,
                 attrs=attrs, name=name, raw=e)
        slots.append(p)
        used.append(p)
    ordered = sorted(used, key=lambda p: p['start'])
    require(all(a['end'] < b['start'] for a, b in zip(ordered, ordered[1:])),
            'overlapping GPT partitions')
    require(len({p['guid'] for p in used}) == len(used), 'duplicate partition GUIDs')
    return raw, slots


class GPTImage:
    def __init__(self, primary, backup, total):
        require(len(primary) == GPT_BLOCKS * SECTOR and len(backup) == GPT_BLOCKS * SECTOR,
                'GPT regions must be 8 sectors each')
        self.primary = bytes(primary)
        self.backup = bytes(backup)
        self.total = total
        self.ph = header_of(self.primary[SECTOR:2 * SECTOR], 1, total)
        self.bh = header_of(self.backup[7 * SECTOR:8 * SECTOR], total - 1, total)
        for key in ('first', 'last', 'disk_guid', 'count', 'width', 'table_blocks'):
            require(self.ph[key] == self.bh[key], f'primary and backup GPT disagree on {key}')
        require(self.primary[510:512] == b'\x55\xaa', 'missing protective MBR')
        mbr_types = [self.primary[446 + i * 16 + 4] for i in range(4)]
        require(mbr_types.count(0xEE) == 1 and all(t in (0, 0xEE) for t in mbr_types),
                'hybrid or missing protective MBR')
        poff = 2 * SECTOR
        boff = (self.bh['table'] - (total - GPT_BLOCKS)) * SECTOR
        require(0 <= boff < len(self.backup), 'backup GPT table outside tail region')
        praw = self.primary[poff:poff + self.ph['count'] * self.ph['width']]
        braw = self.backup[boff:boff + self.bh['count'] * self.bh['width']]
        _, self.pslots = parse_table(praw, self.ph)
        _, self.bslots = parse_table(braw, self.bh)
        require(len(self.pslots) == len(self.bslots), 'GPT slot count mismatch')
        for a, b in zip(self.pslots, self.bslots):
            require(a['used'] == b['used'], 'primary and backup GPT used-slot mismatch')
            if a['used']:
                for key in ('type', 'guid', 'start', 'end', 'name'):
                    require(a[key] == b[key], f'primary and backup GPT disagree on {key}')
        self.poff = poff
        self.boff = boff

    def entries(self):
        return [p for p in self.pslots if p['used']]

    def split(self, requested_bytes):
        require(requested_bytes > 0 and requested_bytes % MIB == 0,
                'partition size must be a positive whole number of MiB')
        require(requested_bytes % SECTOR == 0, 'partition size must align to 4096 bytes')
        require(not any(p['name'].lower() == UNIXNU_NAME for p in self.entries()),
                'unixnu already exists; no resize performed')
        users = [p for p in self.entries() if p['name'] == 'userdata']
        require(len(users) == 1, 'exactly one partition named userdata is required')
        user = users[0]
        require(user['start'] * SECTOR % SECTOR == 0, 'userdata start is not sector aligned')
        require(user['end'] == max(p['end'] for p in self.entries()),
                'userdata is not the last occupied partition')
        used_slots = {p['index'] for p in self.entries()}
        free = next((i for i in range(1, self.ph['count'] + 1) if i not in used_slots), None)
        require(free is not None, 'no free GPT entry for unixnu')
        align = MIB // SECTOR
        end = (user['end'] + 1) // align * align - 1
        blocks = requested_bytes // SECTOR
        start = end + 1 - blocks
        require(start > user['start'] and (start - user['start']) * SECTOR >= MIB,
                'requested size leaves no usable Android userdata')
        require(end <= user['end'], 'requested partition exceeds userdata')
        new_end = start - 1
        new_guid = uuid.uuid4()
        entry = bytearray(128)
        entry[:16] = LINUX_DATA.bytes_le
        entry[16:32] = new_guid.bytes_le
        struct.pack_into('<QQQ', entry, 32, start, end, 0)
        template = ('unixnu'.encode('utf-16le'))
        entry[56:56 + len(template)] = template
        new_primary = bytearray(self.primary)
        new_backup = bytearray(self.backup)
        for region, offset, slots, header_offset in ((new_primary, self.poff, self.pslots, SECTOR),
                                                     (new_backup, self.boff, self.bslots, 7 * SECTOR)):
            raw = bytearray(b''.join(s['raw'] for s in slots))
            # The raw table is the source of truth; change userdata and add unixnu.
            user_index = user['index'] - 1
            struct.pack_into('<Q', raw, user_index * 128 + 40, new_end)
            raw[(free - 1) * 128:free * 128] = entry
            region[offset:offset + len(raw)] = raw
            seal_region(region, header_offset, raw)
        result = GPTImage(bytes(new_primary), bytes(new_backup), self.total)
        p = result.pslots[free - 1]
        require(p['used'] and p['name'] == UNIXNU_NAME and p['start'] == start and p['end'] == end,
                'generated unixnu entry verification failed')
        info = dict(
            userdata_index=user['index'], userdata_start=user['start'],
            userdata_end=new_end, userdata_blocks=start - user['start'],
            old_userdata_blocks=user['end'] - user['start'] + 1,
            unixnu_index=free, unixnu_start=start, unixnu_end=end,
            unixnu_blocks=blocks, unixnu_bytes=requested_bytes,
            tail_gap_blocks=user['end'] - end,
            gpt_table_blocks=self.ph['table_blocks'],
            gpt_backup_table_offset=(self.bh['table'] - (self.total - GPT_BLOCKS)),
        )
        return result, info


def parse_f2fs_superblock(block):
    require(len(block) == SECTOR, 'short F2FS superblock read')
    sb = block[1024:2048]
    magic, = struct.unpack_from('<I', sb, 0)
    log_bs, log_bps = struct.unpack_from('<II', sb, 16)
    block_count, = struct.unpack_from('<Q', sb, 36)
    segs_main, = struct.unpack_from('<I', sb, 68)
    main_blkaddr, = struct.unpack_from('<I', sb, 92)
    require(magic == F2FS_MAGIC, 'userdata does not contain an F2FS superblock')
    require(log_bs == 12, 'F2FS block size must be 4096 bytes')
    require((1 << log_bps) == F2FS_SEGMENT_BLOCKS, 'F2FS segment must be 2 MiB')
    require(block_count > 0 and segs_main > 0, 'invalid F2FS geometry')
    require(main_blkaddr % F2FS_SEGMENT_BLOCKS == 0, 'F2FS main area is not segment aligned')
    return dict(block_count=block_count, main_blkaddr=main_blkaddr,
                segments_main=segs_main, segment_blocks=F2FS_SEGMENT_BLOCKS,
                log_block_size=log_bs, log_blocks_per_segment=log_bps)


def parse_segment_info(text, segments_main):
    valid = {}
    for line in text.splitlines():
        m = re.match(r'^(\d+)\s+(.*)$', line)
        if not m:
            continue
        base = int(m.group(1))
        for i, token in enumerate(m.group(2).split()):
            require('|' in token, 'malformed F2FS segment_info entry')
            _, value = token.split('|', 1)
            try:
                valid[base + i] = int(value)
            except ValueError as exc:
                raise PartitionError('invalid F2FS segment_info count') from exc
    require(len(valid) >= segments_main, 'F2FS segment_info is incomplete')
    missing = [i for i in range(segments_main) if i not in valid]
    require(not missing, 'F2FS segment_info does not cover the main area')
    require(all(valid[i] >= 0 for i in range(segments_main)),
            'F2FS segment_info contains a negative valid-block count')
    return valid


def compute_f2fs_shrink(f2fs, requested_user_blocks, segment_valid, allow_relocation=False):
    current = f2fs['block_count']
    segs = f2fs['segments_main']
    seg = f2fs['segment_blocks']
    require(requested_user_blocks > 0, 'new userdata has no blocks')
    require(requested_user_blocks < current, 'requested size does not leave a smaller userdata')
    require(f2fs['main_blkaddr'] + segs * seg <= current + seg,
            'F2FS geometry is inconsistent')
    rem = current % seg
    available = requested_user_blocks - rem
    require(available > 0, 'new userdata is smaller than one F2FS segment')
    target = available // seg * seg
    require(target >= f2fs['main_blkaddr'] + seg, 'new F2FS would be smaller than its metadata')
    delta = target - f2fs['main_blkaddr']
    require(delta % seg == 0, 'new F2FS size is not aligned to the main area')
    new_segs = delta // seg
    require(0 < new_segs < segs, 'new F2FS segment count is invalid')
    bad = [i for i in range(new_segs, segs) if segment_valid.get(i, 0)]
    bad_blocks = sum(segment_valid.get(i, 0) for i in bad)
    require(allow_relocation or not bad,
            f'{len(bad)} F2FS segments beyond the new boundary still contain valid blocks')
    return dict(block_count_before=current, block_count_after=target,
                block_count_result=current - ((current - target) // seg) * seg,
                segment_blocks=seg, main_blkaddr=f2fs['main_blkaddr'],
                segments_before=segs, segments_after=new_segs,
                bytes_after=target * SECTOR,
                tail_valid_segments=len(bad), tail_valid_blocks=bad_blocks,
                relocation_required=bool(bad))


def adb_run(serial, args, binary=False):
    cmd = ['adb', '-s', serial] + list(args)
    try:
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as exc:
        raise PartitionError('adb was not found') from exc
    if result.returncode:
        err = result.stderr.decode('utf-8', 'replace').strip()
        raise PartitionError(f'adb command failed: {" ".join(cmd[2:4])}: {err or result.returncode}')
    return result.stdout if binary else result.stdout.decode('utf-8', 'replace')


def adb_su(serial, command, binary=False):
    full = 'su -c ' + shlex.quote(command)
    out = adb_run(serial, ['exec-out', full], binary=binary)
    return out


def device_state(serial):
    identity = adb_su(serial, 'id')
    require('uid=0' in identity, 'a root adb shell is required (KernelSU su was not available)')
    userdata = adb_su(serial, 'readlink -f /dev/block/by-name/userdata').strip()
    m = re.match(r'^(/dev/block/(?:sd[a-z]+|mmcblk\d+))\d+$', userdata)
    require(m, f'unsupported userdata block path: {userdata}')
    disk = m.group(1)
    disk_bytes = int(adb_su(serial, f'blockdev --getsize64 {disk}').strip())
    require(disk_bytes % SECTOR == 0, 'physical disk size is not 4096-byte aligned')
    total = disk_bytes // SECTOR
    head = adb_su(serial, f'dd if={disk} bs={SECTOR} count={GPT_BLOCKS} 2>/dev/null', binary=True)
    tail = adb_su(serial, f'dd if={disk} bs={SECTOR} skip={total - GPT_BLOCKS} count={GPT_BLOCKS} 2>/dev/null', binary=True)
    require(len(head) == GPT_BLOCKS * SECTOR and len(tail) == GPT_BLOCKS * SECTOR,
            'short GPT read from device')
    mounts = adb_su(serial, 'cat /proc/mounts')
    source = None
    for line in mounts.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[1] == '/data' and parts[2] == 'f2fs':
            source = parts[0]
            break
    require(source, '/data is not mounted as F2FS')
    sb = adb_su(serial, f'dd if={source} bs={SECTOR} count=1 2>/dev/null', binary=True)
    require(len(sb) == SECTOR, 'short F2FS superblock read')
    seg_path = f'/proc/fs/f2fs/{os.path.basename(source)}/segment_info'
    seg_text = adb_su(serial, f'cat {seg_path}')
    f2fs = parse_f2fs_superblock(sb)
    seg_valid = parse_segment_info(seg_text, f2fs['segments_main'])
    gpt = GPTImage(head, tail, total)
    require(any(p['name'] == 'userdata' for p in gpt.entries()), 'userdata partition not found in GPT')
    return dict(disk=disk, disk_blocks=total, disk_bytes=disk_bytes, gpt_head=head,
                gpt_tail=tail, sb=sb, f2fs=f2fs, segment_valid=seg_valid,
                segment_text=seg_text, mount_source=source, userdata_device=userdata)


def ensure_empty_dir(path):
    path = Path(path)
    if path.exists():
        require(path.is_dir() and not any(path.iterdir()), f'output directory is not empty: {path}')
    else:
        path.mkdir(parents=True)
    return path


def write_bytes(path, data):
    Path(path).write_bytes(data)


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def cmd_inspect(args):
    state = device_state(args.serial)
    out = ensure_empty_dir(args.output)
    write_bytes(out / 'gpt-primary.before', state['gpt_head'])
    write_bytes(out / 'gpt-backup.before', state['gpt_tail'])
    write_bytes(out / 'userdata-meta-before.bin', state['sb'])
    (out / 'segment_info.txt').write_text(state['segment_text'])
    info = dict(schema=SCHEMA, device='annibale', disk_blocks=state['disk_blocks'],
                disk_bytes=state['disk_bytes'], userdata_device=state['userdata_device'],
                mount_source=state['mount_source'], f2fs=state['f2fs'],
                gpt_primary_sha256=sha256_bytes(state['gpt_head']),
                gpt_backup_sha256=sha256_bytes(state['gpt_tail']))
    write_json(out / 'inspect.json', info)
    print(f'inspected {state["disk"]}: {state["disk_blocks"]} blocks; output: {out}')


def load_plan(path):
    path = Path(path)
    data = json.loads(path.read_text())
    require(data.get('schema') == SCHEMA and data.get('device') == 'annibale',
            'unsupported plan file')
    for key in ('gpt_primary_after', 'gpt_backup_after'):
        entry = data['files'][key]
        file_path = path.parent / entry['name']
        require(file_path.is_file(), f'missing plan file: {file_path}')
        require(sha256_path(file_path) == entry['sha256'], f'{entry["name"]} does not match plan')
        data['_' + key] = file_path
    return data


def cmd_plan(args):
    inp = Path(args.input)
    for name in ('gpt-primary.before', 'gpt-backup.before', 'userdata-meta-before.bin', 'segment_info.txt'):
        require((inp / name).is_file(), f'missing input file: {inp / name}')
    requested = size_bytes_from_args(args)
    head = (inp / 'gpt-primary.before').read_bytes()
    tail = (inp / 'gpt-backup.before').read_bytes()
    require(len(head) == GPT_BLOCKS * SECTOR and len(tail) == GPT_BLOCKS * SECTOR,
            'input GPT snapshots must be 8 sectors each')
    total = None
    try:
        info = json.loads((inp / 'inspect.json').read_text())
        total = int(info['disk_blocks'])
    except (OSError, KeyError, ValueError) as exc:
        raise PartitionError('inspect.json with disk_blocks is required') from exc
    gpt = GPTImage(head, tail, total)
    f2fs = parse_f2fs_superblock((inp / 'userdata-meta-before.bin').read_bytes())
    seg_valid = parse_segment_info((inp / 'segment_info.txt').read_text(), f2fs['segments_main'])
    new_gpt, layout = gpt.split(requested)
    users = [p for p in new_gpt.entries() if p['name'] == 'userdata']
    require(len(users) == 1, 'userdata disappeared from generated GPT')
    require(f2fs['block_count'] == layout['old_userdata_blocks'],
            'F2FS does not fill the current userdata partition; refusing to guess its size')
    allow_relocation = bool(getattr(args, 'allow_relocation', False))
    f2fs_plan = compute_f2fs_shrink(f2fs, layout['userdata_blocks'], seg_valid, allow_relocation)
    out = ensure_empty_dir(args.output)
    write_bytes(out / 'gpt-primary.after', new_gpt.primary)
    write_bytes(out / 'gpt-backup.after', new_gpt.backup)
    plan = dict(
        schema=SCHEMA, device='annibale', disk_blocks=total, sector_bytes=SECTOR,
        userdata=dict(index=layout['userdata_index'], start=layout['userdata_start'],
                      old_end=layout['userdata_start'] + layout['old_userdata_blocks'] - 1,
                      new_end=layout['userdata_end'], old_blocks=layout['old_userdata_blocks'],
                      new_blocks=layout['userdata_blocks']),
        unixnu=dict(index=layout['unixnu_index'], name=UNIXNU_NAME, type_guid=str(LINUX_DATA),
                    start=layout['unixnu_start'], end=layout['unixnu_end'],
                    blocks=layout['unixnu_blocks'], bytes=layout['unixnu_bytes']),
        tail_gap_blocks=layout['tail_gap_blocks'], f2fs=f2fs_plan,
        allow_relocation=allow_relocation,
        gpt=dict(table_blocks=layout['gpt_table_blocks'],
                 backup_table_offset=layout['gpt_backup_table_offset']),
        before=dict(gpt_primary_sha256=sha256_bytes(head),
                    gpt_backup_sha256=sha256_bytes(tail)),
        files=dict(
            gpt_primary_after=dict(name='gpt-primary.after', bytes=len(new_gpt.primary),
                                   sha256=sha256_bytes(new_gpt.primary)),
            gpt_backup_after=dict(name='gpt-backup.after', bytes=len(new_gpt.backup),
                                  sha256=sha256_bytes(new_gpt.backup))),
    )
    write_json(out / 'plan.json', plan)
    print(f'unixnu: LBA {layout["unixnu_start"]}..{layout["unixnu_end"]} '
          f'({layout["unixnu_bytes"] / GIB:.3f} GiB)')
    print(f'userdata: LBA {layout["userdata_start"]}..{layout["userdata_end"]} '
          f'({layout["userdata_blocks"] * SECTOR / GIB:.3f} GiB)')
    print(f'F2FS: {f2fs_plan["block_count_before"]} -> {f2fs_plan["block_count_after"]} blocks; '
          f'segments {f2fs_plan["segments_before"]} -> {f2fs_plan["segments_after"]}')
    print(f'output: {out}')


def shell_dd_write(serial, file_path, disk, skip, seek, count):
    command = (f'dd if={file_path} of={disk} bs={SECTOR} skip={skip} seek={seek} '
               f'count={count} conv=notrunc,fsync 2>/dev/null')
    adb_su(serial, command)
    adb_su(serial, 'sync')


def finish_gpt_write(serial, plan, plan_path, state):
    disk = state['disk']
    tb = plan['gpt']['table_blocks']
    boff = plan['gpt']['backup_table_offset']
    remote_dir = f'/data/local/tmp/unixnu-partition-{plan["files"]["gpt_primary_after"]["sha256"][:12]}'
    # Write backup-first, and each header only after its table.  The final primary
    # header is the commit point; the mounted /data must not be rebooted before it.
    shell_dd_write(serial, f'{remote_dir}/gpt-backup.after', disk, boff,
                   state['disk_blocks'] - 1 - tb, tb)
    shell_dd_write(serial, f'{remote_dir}/gpt-backup.after', disk, 7,
                   state['disk_blocks'] - 1, 1)
    shell_dd_write(serial, f'{remote_dir}/gpt-primary.after', disk, 2, 2, tb)
    shell_dd_write(serial, f'{remote_dir}/gpt-primary.after', disk, 1, 1, 1)
    check = device_state(serial)
    require(check['gpt_head'] == plan['_gpt_primary_after'].read_bytes(), 'primary GPT readback mismatch')
    require(check['gpt_tail'] == plan['_gpt_backup_after'].read_bytes(), 'backup GPT readback mismatch')
    print('apply complete; reboot required before the new partition table takes effect')
    print('run: python3 scripts/unixnu-partition.py verify --plan ' + str(plan_path) + ' --serial ' + serial)


def cmd_apply(args):
    require(args.yes, 'apply requires --yes after reviewing plan.json')
    plan_path = Path(args.plan)
    plan = load_plan(plan_path)
    state = device_state(args.serial)
    if getattr(args, 'resume_after_shrink', False):
        fplan = plan['f2fs']
        expected_after = fplan.get('block_count_result')
        if expected_after is None:
            expected_after = fplan['block_count_after'] + (fplan['block_count_before'] - fplan['block_count_after']) % fplan['segment_blocks']
        require(state['disk_blocks'] == plan['disk_blocks'], 'device disk size changed since plan')
        require(sha256_bytes(state['gpt_head']) == plan['before']['gpt_primary_sha256'] and
                sha256_bytes(state['gpt_tail']) == plan['before']['gpt_backup_sha256'],
                'GPT changed since plan')
        require(state['f2fs']['block_count'] == expected_after and
                state['f2fs']['segments_main'] == fplan['segments_after'],
                'F2FS is not at the planned post-shrink size; refusing to resume')
        remote_dir = f'/data/local/tmp/unixnu-partition-{plan["files"]["gpt_primary_after"]["sha256"][:12]}'
        adb_run(args.serial, ['shell', 'mkdir', '-p', remote_dir])
        adb_run(args.serial, ['push', str(plan['_gpt_primary_after']), f'{remote_dir}/gpt-primary.after'])
        adb_run(args.serial, ['push', str(plan['_gpt_backup_after']), f'{remote_dir}/gpt-backup.after'])
        current = device_state(args.serial)
        require(sha256_bytes(current['gpt_head']) == plan['before']['gpt_primary_sha256'] and
                sha256_bytes(current['gpt_tail']) == plan['before']['gpt_backup_sha256'],
                'GPT changed while staging files')
        finish_gpt_write(args.serial, plan, plan_path, current)
        return
    require(state['disk_blocks'] == plan['disk_blocks'], 'device disk size changed since plan')
    require(sha256_bytes(state['gpt_head']) == plan['before']['gpt_primary_sha256'] and
            sha256_bytes(state['gpt_tail']) == plan['before']['gpt_backup_sha256'],
            'GPT changed since plan')
    require(state['f2fs']['block_count'] == plan['f2fs']['block_count_before'],
            'F2FS size changed since plan')
    require(state['f2fs']['segments_main'] == plan['f2fs']['segments_before'] and
            state['f2fs']['main_blkaddr'] == plan['f2fs']['main_blkaddr'],
            'F2FS geometry changed since plan')
    allow_relocation = bool(plan.get('allow_relocation', False))
    compute_f2fs_shrink(state['f2fs'], plan['userdata']['new_blocks'], state['segment_valid'], allow_relocation)
    helper = Path(args.helper)
    require(helper.is_file(), f'helper not found: {helper}')
    magic = helper.read_bytes()[:20]
    require(magic[:4] == b'\x7fELF' and magic[4] == 2 and magic[5] == 1 and
            int.from_bytes(magic[18:20], 'little') == 183,
            'helper must be a little-endian AArch64 ELF (build scripts/partition/f2fs-resize)')
    remote_dir = f'/data/local/tmp/unixnu-partition-{plan["files"]["gpt_primary_after"]["sha256"][:12]}'
    adb_run(args.serial, ['shell', 'mkdir', '-p', remote_dir])
    adb_run(args.serial, ['push', str(helper), f'{remote_dir}/f2fs-resize'])
    adb_run(args.serial, ['push', str(plan['_gpt_primary_after']), f'{remote_dir}/gpt-primary.after'])
    adb_run(args.serial, ['push', str(plan['_gpt_backup_after']), f'{remote_dir}/gpt-backup.after'])
    # Pushing small files can allocate blocks in the F2FS tail.  Recheck after staging.
    current = device_state(args.serial)
    require(sha256_bytes(current['gpt_head']) == plan['before']['gpt_primary_sha256'] and
            sha256_bytes(current['gpt_tail']) == plan['before']['gpt_backup_sha256'],
            'GPT changed while staging files')
    compute_f2fs_shrink(current['f2fs'], plan['userdata']['new_blocks'], current['segment_valid'], allow_relocation)
    adb_su(args.serial, f'chmod 755 {remote_dir}/f2fs-resize')
    result = adb_su(args.serial, f'{remote_dir}/f2fs-resize /data {plan["f2fs"]["block_count_after"]}')
    require('done' in result, 'F2FS shrink helper did not report success')
    after_fs = parse_f2fs_superblock(adb_su(args.serial,
        f'dd if={current["mount_source"]} bs={SECTOR} count=1 2>/dev/null', binary=True))
    fplan = plan['f2fs']
    expected_after = fplan.get('block_count_result')
    if expected_after is None:
        expected_after = fplan['block_count_after'] + (fplan['block_count_before'] - fplan['block_count_after']) % fplan['segment_blocks']
    require(after_fs['block_count'] == expected_after,
            'F2FS superblock does not match the planned size after shrink')
    require(after_fs['segments_main'] == plan['f2fs']['segments_after'],
            'F2FS superblock does not match the planned segment count after shrink')
    adb_su(args.serial, 'sync')
    finish_gpt_write(args.serial, plan, plan_path, current)


def cmd_verify(args):
    plan = load_plan(args.plan)
    state = device_state(args.serial)
    require(state['gpt_head'] == plan['_gpt_primary_after'].read_bytes(), 'primary GPT does not match plan')
    require(state['gpt_tail'] == plan['_gpt_backup_after'].read_bytes(), 'backup GPT does not match plan')
    part = next((p for p in GPTImage(state['gpt_head'], state['gpt_tail'], state['disk_blocks']).entries()
                 if p['name'] == UNIXNU_NAME), None)
    require(part and part['start'] == plan['unixnu']['start'] and part['end'] == plan['unixnu']['end'],
            'unixnu partition does not match plan')
    f2fs = state['f2fs']
    require(plan['f2fs']['block_count_after'] <= f2fs['block_count'] <= plan['userdata']['new_blocks'],
            'F2FS size is outside the new userdata partition')
    print(f'verified unixnu LBA {part["start"]}..{part["end"]} and F2FS {f2fs["block_count"]} blocks')


def add_size_args(p):
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--size-gib', help='unixnu size in GiB, whole MiB increments')
    g.add_argument('--size-mib', help='unixnu size in MiB (integer)')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('inspect', help='read GPT/F2FS state through root adb')
    p.add_argument('--serial', required=True)
    p.add_argument('--output', required=True)
    p.set_defaults(func=cmd_inspect)
    p = sub.add_parser('plan', help='calculate a plan without touching the device')
    p.add_argument('--input', required=True)
    add_size_args(p)
    p.add_argument('--output', required=True)
    p.add_argument('--allow-relocation', action='store_true',
                   help='let F2FS online shrink move cursor segments and GC the tail')
    p.set_defaults(func=cmd_plan)
    p = sub.add_parser('apply', help='shrink F2FS and write the planned GPT')
    p.add_argument('--plan', required=True)
    p.add_argument('--serial', required=True)
    p.add_argument('--helper', default=str(Path(__file__).resolve().parent / 'partition' / 'f2fs-resize'))
    p.add_argument('--yes', action='store_true')
    p.add_argument('--resume-after-shrink', action='store_true',
                   help='F2FS was already shrunk by a previous attempt; only write and verify GPT')
    p.set_defaults(func=cmd_apply)
    p = sub.add_parser('verify', help='verify the applied layout after reboot')
    p.add_argument('--plan', required=True)
    p.add_argument('--serial', required=True)
    p.set_defaults(func=cmd_verify)
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (PartitionError, OSError, ValueError, json.JSONDecodeError) as exc:
        print(f'unixnu-partition: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
