import importlib.util
import tempfile
import tomllib
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prelink_policy.py"
spec = importlib.util.spec_from_file_location("prelink_policy", SCRIPT)
policy_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy_mod)


class PrelinkPolicyTest(unittest.TestCase):
    def policy(self, replaces):
        return {
            "schema_version": 1,
            "profile": "test",
            "phases": {
                "boot": {
                    "roots": ["com.apple.kec.corecrypto", "com.apple.filesystems.apfs"],
                    "exclude": ["com.apple.iokit.IOAVFamily"],
                    "replace": replaces,
                }
            },
        }

    def test_resolve_adds_bang_exclusions(self):
        roots, report = policy_mod.resolve_phase(self.policy([]), "boot")
        self.assertEqual(roots[:2], ["com.apple.kec.corecrypto", "com.apple.filesystems.apfs"])
        self.assertIn("!com.apple.iokit.IOAVFamily", roots)
        self.assertIn("com.apple.iokit.IOAVFamily", report["excluded"])

    def test_active_replace_requires_selected_component(self):
        p = self.policy([{"apple": "com.apple.iokit.IOGPUFamily", "component": "Adreno830", "status": "active"}])
        with self.assertRaises(ValueError):
            policy_mod.resolve_phase(p, "boot", {"components": {"include": []}})

    def test_planned_replace_is_not_applied(self):
        p = self.policy([{"apple": "com.apple.iokit.IOGPUFamily", "component": "Adreno830", "status": "planned"}])
        roots, report = policy_mod.resolve_phase(p, "boot", {"components": {"include": []}})
        self.assertNotIn("!com.apple.iokit.IOGPUFamily", roots)
        self.assertEqual(report["replace"][0]["status"], "planned")

    def test_root_exclude_conflict(self):
        p = self.policy([])
        p["phases"]["boot"]["exclude"].append("com.apple.kec.corecrypto")
        with self.assertRaises(ValueError):
            policy_mod.resolve_phase(p, "boot")

    def test_update_profile_only_changes_roots(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "profile.toml"
            p.write_text('["kernel"."prelink"]\n"roots" = ["old"]\n"other" = 1\n')
            policy_mod.update_profile(p, ["a", "!b"])
            text = p.read_text()
            self.assertIn('"roots" = ["a", "!b"]', text)
            self.assertIn('"other" = 1', text)


if __name__ == "__main__":
    unittest.main()
