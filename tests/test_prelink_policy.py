import runpy
from pathlib import Path
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
resolve = runpy.run_path(str(ROOT/'scripts/prelink_policy.py'))['resolve_phase']
parse = runpy.run_path(str(ROOT/'tools/k90-auto/prelink-debug.py'))['parse']


class Tests(unittest.TestCase):
    def test_failed_worker(self):
        fetch = runpy.run_path(str(ROOT/'tools/k90-auto/prelink-debug.py'))['fetch']
        for ok, rc in [(False, 0), (True, 1), (True, None)]:
            with self.assertRaises(ValueError):
                fetch(dict(ok=ok, exitCode=rc), None)

    def test_replacement(self):
        spec = dict(roots=['a', '!b'], replace=[dict(apple='c', component='x')])
        policy = dict(phases=dict(test=spec), schema_version=1, profile='test')
        with self.assertRaises(ValueError):
            resolve(policy, 'test', {'components': {'include': ['x']}})
        spec['replace'][0]['status'] = 'planned'
        self.assertEqual(resolve(policy, 'test')[0], ['a','!b'])

    def test_slide(self):
        identity = dict(uuid=str(uuid.uuid4()), slide='0x1000')
        log = 'panic Kernel UUID: '+identity['uuid']+' PC: 0x1020'
        self.assertEqual(parse(log, identity, {})[0]['normalized'], '0x20')
        with self.assertRaises(ValueError):
            parse(log, dict(identity, uuid=str(uuid.uuid4())), {})
