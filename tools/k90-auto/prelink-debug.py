#!/usr/bin/env python3
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import tempfile
import uuid


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse(text, identity, mapping):
    if not re.search(r'panic|unmapped', text, re.I):
        return []
    ids = re.findall(r'(?:kernel|kernelcache) UUID:\s*([0-9a-f-]+)', text, re.I)
    if not ids or any(uuid.UUID(x) != uuid.UUID(identity['uuid']) for x in ids):
        raise ValueError('missing or mismatched kernel UUID')
    slide = int(identity['slide'], 0)
    if any(int(x, 16) != slide for x in re.findall(r'kernel slide:\s*(0x[0-9a-f]+)', text, re.I)):
        raise ValueError('slide mismatch')
    result = []
    for label, raw in re.findall(r'\b(pc|lr|far|unmapped target)\s*[:=]?\s*(0x[0-9a-f]+)', text, re.I):
        address = int(raw, 16) - slide
        matches = []
        for kind in ('functions', 'data'):
            for original, info in mapping.get(kind, {}).items():
                base = int(info['native'], 16) + int(info.get('addend', 0))
                if base <= address < base + int(info.get('size', 1)):
                    matches.append(dict(original=original, symbol=info.get('name'), owner=info.get('owner'), kind=kind))
        result.append(dict(label=label, raw=raw, normalized=hex(address), matches=matches))
    return result


def boot(serial, image, expected):
    if digest(image) != expected:
        raise ValueError('boot hash mismatch')
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        devices = subprocess.check_output(['fastboot', 'devices'], text=True, timeout=5)
        if any(line.split()[:2] == [serial, 'fastboot'] for line in devices.splitlines()):
            subprocess.run(['fastboot', '-s', serial, 'boot', image], check=True, timeout=90)
            return
        time.sleep(1)
    raise TimeoutError('fastboot did not return')


def fetch(build, destination):
    if build.get('ok') is not True or build.get('exitCode') != 0:
        raise ValueError('remote worker failed')
    fields = dict(line.split('=', 1) for line in build['stdoutTail'].splitlines() if line.startswith('K90_') and '=' in line)
    folder = fields.get('K90_ARCHIVE', '')
    if not re.fullmatch(r'out/annibale/ios-27\.2\.1-24B156-v57ap-strict-auto/annibale/prelink-auto/archive/[0-9]+', folder):
        raise ValueError('unexpected archive')
    target = Path(tempfile.mkdtemp(prefix='k90-', dir=destination))
    remote = 'nextmoe-build:/srv/nextmoe-build/workspace/unixnu-rework-2662/UniXNU/' + folder
    def copy(name, expected):
        subprocess.run(['scp', remote+'/'+name, target/name], check=True, timeout=180)
        if digest(target/name) != expected:
            raise ValueError('hash mismatch: '+name)
    copy('sha256.json', fields['K90_MANIFEST'])
    hashes = json.loads((target/'sha256.json').read_text())
    if hashes['boot.img'] != fields['K90_BOOT_SHA256']:
        raise ValueError('archive mismatch')
    for name in ('kernel.map.json', 'kernel.json', 'kernel.macho', 'profile.toml', 'boot.img'):
        copy(name, hashes[name])
    return target/'boot.img', hashes['boot.img']


def listen(a):
    if not (a.adb or a.log or a.uart):
        return sys.stdin.read()
    import selectors
    from collections import deque
    import os
    cmd = (['adb', '-s', a.serial, 'logcat', '-T', '1'] if a.adb else
           ['tail', '-n', '0', '-F', '--', a.log] if a.log else ['cat', '--', a.uart])
    chunks = deque(maxlen=128)
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as process, selectors.DefaultSelector() as sel:
        try:
            sel.register(process.stdout, selectors.EVENT_READ)
            while True:
                if not sel.select(2):
                    if re.search(rb'panic|unmapped', b''.join(chunks), re.I):
                        break
                    continue
                chunk = os.read(process.stdout.fileno(), 4096)
                if not chunk:
                    break
                chunks.append(chunk)
                if b'K90_PANIC_END' in chunk:
                    break
        finally:
            process.terminate()
    return b''.join(chunks).decode(errors='replace')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('manifest', type=Path)
    p.add_argument('--queue', type=Path, required=True)
    p.add_argument('--serial', default='35a6698b')
    p.add_argument('--execute', action='store_true')
    sources = p.add_mutually_exclusive_group()
    sources.add_argument('--adb', action='store_true')
    sources.add_argument('--uart', type=Path)
    sources.add_argument('--log', type=Path)
    p.add_argument('--attempts', type=int, choices=(1, 2, 3), default=1)
    a = p.parse_args()
    m = json.loads(a.manifest.read_text())
    for field in ('image', 'map'):
        if digest(Path(m[field])) != m[field+'_sha256']:
            p.error(field+' identity mismatch')
    text = listen(a)
    events = parse(text, m, json.loads(Path(m['map']).read_text()))
    if not events:
        return
    queue = json.loads(a.queue.read_text()) if a.queue.exists() else []
    history = [e for e in queue if e.get('device') == a.serial]
    entry = dict(device=a.serial, events=events, uuid=m['uuid'], sha256=m['image_sha256'], executed=a.execute)
    queue.append(entry)
    a.queue.write_text(json.dumps(queue, indent=2))
    if not a.execute:
        return
    rollback = Path(m['rollback'])
    if digest(rollback) != m['rollback_sha256']:
        p.error('rollback hash mismatch')
    if sum(bool(e.get('executed')) for e in history) >= a.attempts:
        boot(a.serial, rollback, m['rollback_sha256'])
        raise SystemExit('attempt limit; rollback requested')
    try:
        response = subprocess.run(['node', '/home/icecat/dsh-remote-build/bin/nextmoe-remote', 'run', '--project',
                        '/home/icecat/rework', '--', 'K90_BUILD_HOST=nextmoe-build ./unixnu prelink-auto run'],
                       check=True, timeout=7200, capture_output=True, text=True)
        build = json.loads(response.stdout)
        image, expected = fetch(build, a.queue.parent)
        entry.update(next_sha256=expected, archive=str(image.parent))
        a.queue.write_text(json.dumps(queue, indent=2))
        if expected == m['image_sha256']:
            raise ValueError('unchanged image')
        boot(a.serial, image, expected)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        boot(a.serial, rollback, m['rollback_sha256'])
        raise


if __name__ == '__main__':
    main()
