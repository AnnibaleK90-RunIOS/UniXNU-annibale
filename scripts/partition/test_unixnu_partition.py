#!/usr/bin/env python3
"""Host-only tests for scripts/unixnu-partition.py; no adb or phone is used."""

from __future__ import annotations

import argparse
import importlib.util
import json
import struct
import contextlib
import io
import tempfile
import unittest
import uuid
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('unixnu_partition', ROOT / 'scripts' / 'unixnu-partition.py')
up = importlib.util.module_from_spec(spec)
spec.loader.exec_module(up)

SECTOR = up.SECTOR
MIB = up.MIB
GIB = up.GIB
COUNT = 128
TABLE_BLOCKS = 4
TABLE_RAW = COUNT * 128
HEAD_BLOCKS = 8
TAIL_BLOCKS = 8


def entry_for(name, start, end, type_guid, attrs=0):
    e = bytearray(128)
    e[:16] = uuid.uuid5(uuid.NAMESPACE_OID, 'type:' + name).bytes_le
    e[16:32] = uuid.uuid5(uuid.NAMESPACE_OID, 'part:' + name).bytes_le
    struct.pack_into('<QQQ', e, 32, start, end, attrs)
    enc = name.encode('utf-16le')
    e[56:56 + len(enc)] = enc
    return e


def gpt_header(total, lba, entries_lba, first_usable, last_usable, table):
    b = bytearray(SECTOR)
    struct.pack_into('<8sIIIIQQQQ16sQIII', b, 0, b'EFI PART', 0x10000, 92, 0, 0,
                     lba, total - 1 if lba == 1 else 1, first_usable, last_usable,
                     uuid.uuid5(uuid.NAMESPACE_OID, 'disk').bytes_le, entries_lba,
                     COUNT, 128, zlib.crc32(table) & 0xffffffff)
    struct.pack_into('<I', b, 16, 0)
    struct.pack_into('<I', b, 16, zlib.crc32(b[:92]) & 0xffffffff)
    return bytes(b)


def make_gpt(total, parts, attrs_primary=None, attrs_backup=None):
    """Build valid primary/backup 8-sector GPT snapshots for unit tests."""
    first_usable = 34
    last_usable = total - 2 - TABLE_BLOCKS
    ptable = bytearray(TABLE_RAW)
    btable = bytearray(TABLE_RAW)
    for i, p in enumerate(parts):
        ptable[i * 128:(i + 1) * 128] = entry_for(p['name'], p['start'], p['end'], up.LINUX_DATA,
                                                   (attrs_primary or {}).get(p['name'], p.get('attrs', 0)))
        btable[i * 128:(i + 1) * 128] = entry_for(p['name'], p['start'], p['end'], up.LINUX_DATA,
                                                   (attrs_backup or {}).get(p['name'], p.get('attrs', 0)))
    ptable, btable = bytes(ptable), bytes(btable)
    head = bytearray(HEAD_BLOCKS * SECTOR)
    head[510:512] = b'\x55\xaa'
    head[446 + 4] = 0xee
    head[SECTOR:2 * SECTOR] = gpt_header(total, 1, 2, first_usable, last_usable, ptable)
    head[2 * SECTOR:2 * SECTOR + TABLE_RAW] = ptable
    tail = bytearray(TAIL_BLOCKS * SECTOR)
    # Backup entries are at total - 1 - TABLE_BLOCKS and the header at total - 1.
    boff = 3
    tail[boff * SECTOR:boff * SECTOR + TABLE_RAW] = btable
    tail[7 * SECTOR:8 * SECTOR] = gpt_header(total, total - 1, total - 1 - TABLE_BLOCKS,
                                             first_usable, last_usable, btable)
    return bytes(head), bytes(tail)


def make_sb(block_count, main=307200, segments=None):
    if segments is None:
        rem = block_count % 512
        segments = (block_count - main - rem) // 512
    b = bytearray(SECTOR)
    base = 1024
    struct.pack_into('<I', b, base + 0, up.F2FS_MAGIC)
    struct.pack_into('<II', b, base + 16, 12, 9)
    struct.pack_into('<Q', b, base + 36, block_count)
    struct.pack_into('<I', b, base + 68, segments)
    struct.pack_into('<I', b, base + 92, main)
    return bytes(b)


def make_segment_info(segments, valid=None):
    valid = valid or {}
    lines = ['format: segment_type|valid_blocks', 'segment_type(0:HD, 1:WD, 2:CD, 3:HN, 4:WN, 5:CN)']
    for base in range(0, segments, 10):
        toks = []
        for i in range(base, min(base + 10, segments)):
            toks.append(f'0|{valid.get(i, 0)}')
        lines.append(f'{base:<10d}' + ' '.join(toks))
    return '\n'.join(lines) + '\n'


def small_fixture(total=2_000_000, start=100_000, carve_mib=256, tail_valid=0):
    end = total - 6
    parts = [
        {'name': 'boot', 'start': 34, 'end': start - 1},
        {'name': 'userdata', 'start': start, 'end': end},
    ]
    head, tail = make_gpt(total, parts)
    userdata_blocks = end - start + 1
    sb = make_sb(userdata_blocks)
    f2fs = up.parse_f2fs_superblock(sb)
    valid = {}
    if tail_valid:
        valid[f2fs['segments_main'] - 1] = tail_valid
    return dict(total=total, start=start, end=end, head=head, tail=tail, sb=sb,
                f2fs=f2fs, segment_text=make_segment_info(f2fs['segments_main'], valid),
                carve_mib=carve_mib)


class GptTests(unittest.TestCase):
    def test_size_forms(self):
        self.assertEqual(up.size_bytes_from_args(argparse.Namespace(size_gib='32', size_mib=None)), 32 * GIB)
        self.assertEqual(up.size_bytes_from_args(argparse.Namespace(size_gib='32.5', size_mib=None)), 32 * GIB + 512 * MIB)
        self.assertEqual(up.size_bytes_from_args(argparse.Namespace(size_gib=None, size_mib='131073')), 131073 * MIB)
        with self.assertRaises(up.PartitionError):
            up.size_bytes_from_args(argparse.Namespace(size_gib='0.001', size_mib=None))
        with self.assertRaises(up.PartitionError):
            up.size_bytes_from_args(argparse.Namespace(size_gib=None, size_mib='0'))

    def test_k90_geometry_all_sizes(self):
        total = 128_623_616
        start = 3_518_464
        end = 128_623_610
        head, tail = make_gpt(total, [
            {'name': 'super', 'start': 34, 'end': start - 1},
            {'name': 'userdata', 'start': start, 'end': end},
        ])
        gpt = up.GPTImage(head, tail, total)
        for gib, expected_start in ((32, 120_234_752), (64, 111_846_144), (128, 95_068_928)):
            new, info = gpt.split(gib * GIB)
            self.assertEqual(info['unixnu_start'], expected_start)
            self.assertEqual(info['unixnu_end'], 128_623_359)
            self.assertEqual(info['unixnu_bytes'], gib * GIB)
            self.assertEqual(info['userdata_end'], expected_start - 1)

    def test_preserves_gpt_attrs_and_other_entries(self):
        total = 2_000_000
        start = 100_000
        end = total - 6
        head, tail = make_gpt(total, [
            {'name': 'boot', 'start': 34, 'end': start - 1},
            {'name': 'userdata', 'start': start, 'end': end},
        ], attrs_primary={'userdata': 1, 'boot': 0x2}, attrs_backup={'userdata': 8, 'boot': 0x10})
        gpt = up.GPTImage(head, tail, total)
        new, info = gpt.split(256 * MIB)
        p = next(x for x in new.pslots if x['name'] == 'userdata')
        b = next(x for x in new.bslots if x['name'] == 'userdata')
        self.assertEqual((p['attrs'], b['attrs']), (1, 8))
        pb = next(x for x in new.pslots if x['name'] == 'boot')
        bb = next(x for x in new.bslots if x['name'] == 'boot')
        self.assertEqual((pb['attrs'], bb['attrs']), (0x2, 0x10))
        up1 = next(x for x in new.pslots if x['name'] == 'unixnu')
        up2 = next(x for x in new.bslots if x['name'] == 'unixnu')
        self.assertEqual(up1['guid'], up2['guid'])
        self.assertEqual(up1['type'], up.LINUX_DATA)

    def test_rejects_existing_unixnu_and_no_space(self):
        total = 2_000_000
        start = 100_000
        head, tail = make_gpt(total, [
            {'name': 'unixnu', 'start': 34, 'end': 100},
            {'name': 'userdata', 'start': start, 'end': total - 6},
        ])
        with self.assertRaisesRegex(up.PartitionError, 'already exists'):
            up.GPTImage(head, tail, total).split(1 * MIB)
        with self.assertRaisesRegex(up.PartitionError, 'usable Android userdata'):
            up.GPTImage(*make_gpt(total, [
                {'name': 'boot', 'start': 34, 'end': start - 1},
                {'name': 'userdata', 'start': start, 'end': total - 6},
            ]), total).split(20 * GIB)

    def test_rejects_corrupt_gpt(self):
        f = small_fixture()
        bad = bytearray(f['head'])
        bad[SECTOR + 16] ^= 1
        with self.assertRaises(up.PartitionError):
            up.GPTImage(bytes(bad), f['tail'], f['total'])


class F2fsTests(unittest.TestCase):
    def test_superblock_and_segment_layout(self):
        f = small_fixture()
        f2fs = up.parse_f2fs_superblock(f['sb'])
        self.assertEqual(f2fs['block_count'], f['end'] - f['start'] + 1)
        self.assertEqual(f2fs['main_blkaddr'] % 512, 0)
        tail = up.parse_segment_info(f['segment_text'], f2fs['segments_main'])
        self.assertEqual(len([v for i, v in tail.items() if i >= f2fs['segments_main'] - 1]), 1)
        self.assertGreaterEqual(len(tail), f2fs['segments_main'])

    def test_shrink_target_is_segment_aligned(self):
        f = small_fixture()
        f2fs = up.parse_f2fs_superblock(f['sb'])
        seg = up.parse_segment_info(f['segment_text'], f2fs['segments_main'])
        new_blocks = (f['end'] - f['start'] + 1) - 256 * 512 * 2  # 2 MiB
        plan = up.compute_f2fs_shrink(f2fs, new_blocks, seg)
        self.assertEqual(plan['block_count_after'] % 512, 0)
        self.assertLessEqual(plan['block_count_after'], new_blocks)
        self.assertLess(plan['segments_after'], f2fs['segments_main'])

    def test_refuses_nonempty_tail_segment(self):
        f = small_fixture(tail_valid=1)
        f2fs = up.parse_f2fs_superblock(f['sb'])
        seg = up.parse_segment_info(f['segment_text'], f2fs['segments_main'])
        new_blocks = (f['end'] - f['start'] + 1) - 256 * 512 * 2
        with self.assertRaisesRegex(up.PartitionError, 'still contain valid blocks'):
            up.compute_f2fs_shrink(f2fs, new_blocks, seg)
        plan = up.compute_f2fs_shrink(f2fs, new_blocks, seg, allow_relocation=True)
        self.assertEqual(plan['tail_valid_segments'], 1)
        self.assertEqual(plan['tail_valid_blocks'], 1)
        self.assertTrue(plan['relocation_required'])

    def test_incomplete_segment_info(self):
        with self.assertRaisesRegex(up.PartitionError, 'incomplete'):
            up.parse_segment_info('0 0|0 0|0\n', 100)


class PlanApplyTests(unittest.TestCase):
    def _make_input(self, root, f):
        inp = root / 'input'
        inp.mkdir()
        (inp / 'gpt-primary.before').write_bytes(f['head'])
        (inp / 'gpt-backup.before').write_bytes(f['tail'])
        (inp / 'userdata-meta-before.bin').write_bytes(f['sb'])
        (inp / 'segment_info.txt').write_text(f['segment_text'])
        (inp / 'inspect.json').write_text(json.dumps({'disk_blocks': f['total']}))
        return inp

    def _plan(self, root, f, mib=256):
        inp = self._make_input(root, f)
        out = root / 'plan'
        args = argparse.Namespace(input=str(inp), size_gib=None, size_mib=str(mib),
                                  output=str(out))
        with contextlib.redirect_stdout(io.StringIO()) as stream:
            up.cmd_plan(args)
        return out

    def _device_state(self, f, gpt_after=None, sb=None, f2fs=None, seg_text=None):
        f2fs = f2fs or f['f2fs']
        seg_text = seg_text or f['segment_text']
        seg = up.parse_segment_info(seg_text, f2fs['segments_main'])
        return dict(disk='/dev/block/sda', disk_blocks=f['total'], disk_bytes=f['total'] * SECTOR,
                    gpt_head=gpt_after[0] if gpt_after else f['head'],
                    gpt_tail=gpt_after[1] if gpt_after else f['tail'],
                    sb=sb or f['sb'], f2fs=f2fs, segment_valid=seg, segment_text=seg_text,
                    mount_source='/dev/block/dm-test', userdata_device='/dev/block/sda-test')

    def test_plan_writes_only_host_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f = small_fixture()
            out = self._plan(root, f)
            plan = json.loads((out / 'plan.json').read_text())
            self.assertEqual(plan['schema'], 1)
            self.assertEqual(plan['unixnu']['bytes'], 256 * MIB)
            self.assertEqual(plan['f2fs']['block_count_after'] % 512, 0)
            self.assertTrue((out / 'gpt-primary.after').is_file())
            self.assertTrue((out / 'gpt-backup.after').is_file())
            # Planning must not modify the input snapshots.
            self.assertEqual((root / 'input' / 'gpt-primary.before').read_bytes(), f['head'])

    def test_plan_requires_explicit_tail_relocation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f = small_fixture(tail_valid=1)
            inp = self._make_input(root, f)
            args = argparse.Namespace(input=str(inp), size_gib=None, size_mib='256',
                                      output=str(root / 'plan-refused'))
            with self.assertRaisesRegex(up.PartitionError, 'still contain valid blocks'):
                with contextlib.redirect_stdout(io.StringIO()):
                    up.cmd_plan(args)
            args = argparse.Namespace(input=str(inp), size_gib=None, size_mib='256',
                                      output=str(root / 'plan-allowed'), allow_relocation=True)
            with contextlib.redirect_stdout(io.StringIO()):
                up.cmd_plan(args)
            plan = json.loads((root / 'plan-allowed' / 'plan.json').read_text())
            self.assertTrue(plan['allow_relocation'])
            self.assertEqual(plan['f2fs']['tail_valid_segments'], 1)

    def test_apply_orders_backup_before_primary(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f = small_fixture()
            out = self._plan(root, f)
            plan = json.loads((out / 'plan.json').read_text())
            helper = root / 'helper'
            h = bytearray(64)
            h[:4] = b'\x7fELF'
            h[4], h[5] = 2, 1
            struct.pack_into('<H', h, 18, 183)
            helper.write_bytes(h)
            pre = self._device_state(f)
            after_fs = up.parse_f2fs_superblock(make_sb(plan['f2fs']['block_count_result'],
                                                         segments=plan['f2fs']['segments_after']))
            after_seg_text = make_segment_info(plan['f2fs']['segments_after'])
            post = self._device_state(f, gpt_after=(plan['files']['gpt_primary_after']['sha256'],
                                                    None), sb=make_sb(plan['f2fs']['block_count_result'],
                                                                       segments=plan['f2fs']['segments_after']),
                                      f2fs=after_fs, seg_text=after_seg_text)
            # Use the real bytes in the final readback; only device_state is mocked.
            post['gpt_head'] = (out / 'gpt-primary.after').read_bytes()
            post['gpt_tail'] = (out / 'gpt-backup.after').read_bytes()
            calls = []
            def fake_su(serial, command, binary=False):
                calls.append(command)
                if 'f2fs-resize /data' in command:
                    return 'f2fs-resize: done\n'
                if command.startswith('dd if=/dev/block/dm-test'):
                    return make_sb(plan['f2fs']['block_count_result'],
                                   segments=plan['f2fs']['segments_after'])
                return '' if not binary else b''
            states = iter([pre, pre, post])
            with mock.patch.object(up, 'device_state', side_effect=lambda serial: next(states)), \
                 mock.patch.object(up, 'adb_run', return_value=b''), \
                 mock.patch.object(up, 'adb_su', side_effect=fake_su):
                args = argparse.Namespace(plan=str(out / 'plan.json'), serial='TEST',
                                          helper=str(helper), yes=True)
                with contextlib.redirect_stdout(io.StringIO()):
                    up.cmd_apply(args)
            dd = [c for c in calls if 'gpt-' in c and 'dd if=' in c]
            self.assertEqual(len(dd), 4)
            self.assertIn('gpt-backup.after', dd[0]); self.assertIn('seek=1999995', dd[0])
            self.assertIn('gpt-backup.after', dd[1]); self.assertIn('skip=7', dd[1])
            self.assertIn('gpt-primary.after', dd[2]); self.assertIn('skip=2', dd[2])
            self.assertIn('gpt-primary.after', dd[3]); self.assertIn('skip=1', dd[3])
            self.assertLess(calls.index(next(c for c in calls if 'f2fs-resize /data' in c)),
                            calls.index(dd[0]))

    def test_apply_stops_when_shrink_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f = small_fixture()
            out = self._plan(root, f)
            helper = root / 'helper'
            h = bytearray(64); h[:4] = b'\x7fELF'; h[4], h[5] = 2, 1
            struct.pack_into('<H', h, 18, 183); helper.write_bytes(h)
            pre = self._device_state(f)
            calls = []
            def fail_su(serial, command, binary=False):
                calls.append(command)
                if 'f2fs-resize /data' in command:
                    raise up.PartitionError('simulated shrink failure')
                return '' if not binary else b''
            with mock.patch.object(up, 'device_state', return_value=pre), \
                 mock.patch.object(up, 'adb_run', return_value=b''), \
                 mock.patch.object(up, 'adb_su', side_effect=fail_su):
                args = argparse.Namespace(plan=str(out / 'plan.json'), serial='TEST',
                                          helper=str(helper), yes=True)
                with self.assertRaisesRegex(up.PartitionError, 'simulated shrink failure'):
                    up.cmd_apply(args)
            self.assertFalse(any('gpt-' in c and 'dd if=' in c for c in calls))


if __name__ == '__main__':
    unittest.main(verbosity=2)
