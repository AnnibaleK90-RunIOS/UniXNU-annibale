#!/usr/bin/env python3
"""Resolve an annotated prelink closure policy into UniXNU [kernel.prelink].roots.

The policy file is the source of truth for root selection; this script never
modifies a profile unless --write-profile is passed, and never hides a missing
component or a conflicting exclude silently.
"""
import argparse
import json
import re
import tomllib
from pathlib import Path


def load_policy(path: Path) -> dict:
    data = tomllib.loads(path.read_text())
    if data.get("schema_version") != 1:
        raise ValueError("prelink-policy: unsupported schema_version")
    if not data.get("profile"):
        raise ValueError("prelink-policy: profile is required")
    if not data.get("phases"):
        raise ValueError("prelink-policy: at least one phase is required")
    return data


def resolve_phase(policy: dict, phase: str, board: dict | None = None) -> tuple[list[str], dict]:
    phases = policy["phases"]
    if phase not in phases:
        raise ValueError(f"prelink-policy: unknown phase {phase!r}; have {', '.join(sorted(phases))}")
    spec = phases[phase]
    positive = [r for r in spec.get("roots", []) if not r.startswith("!")]
    excluded = {r[1:] for r in spec.get("roots", []) if r.startswith("!")}
    excluded.update(spec.get("exclude", []))
    conflicts = sorted(set(positive) & excluded)
    if conflicts:
        raise ValueError("prelink-policy: root and exclude conflict: " + ", ".join(conflicts))
    if not positive:
        raise ValueError(f"prelink-policy: phase {phase} has no roots")

    selected_components = set()
    if board:
        selected_components = set(board.get("components", {}).get("include", []))
    replaced = {}
    for item in spec.get("replace", []):
        apple = item.get("apple")
        component = item.get("component")
        if not apple or not component:
            raise ValueError(f"prelink-policy: replace entry needs apple and component: {item}")
        if apple in positive:
            raise ValueError(f"prelink-policy: replace target is also a root: {apple}")
        status = item.get("status", "active")
        if status not in ('planned', 'active'):
            raise ValueError(f'unknown replacement status: {status}')
        if status == "active" and component not in selected_components:
            raise ValueError(f"prelink-policy: replace {apple} needs selected component {component}")
        if status != "planned":
            for key in ('provider', 'service', 'abi', 'lifecycle', 'failure_mode', 'verification'):
                if not isinstance(item.get(key), str) or not item[key].strip():
                    raise ValueError(f'{apple}: missing service boundary {key}')
            if apple in replaced:
                raise ValueError(f'duplicate replacement {apple}')
            replaced[apple] = component
            excluded.add(apple)
    roots = positive + ["!" + name for name in sorted(excluded) if name not in positive]
    report = {
        "schema_version": policy["schema_version"],
        "profile": policy["profile"],
        "phase": phase,
        "kept_roots": positive,
        "replaced": replaced,
        "counts": {"roots": len(positive), "excluded": len(excluded - replaced.keys()), "replaced": len(replaced)},
        "excluded": sorted(excluded),
        "replace": spec.get("replace", []),
        "roots": roots,
    }
    return roots, report


def update_profile(profile: Path, roots: list[str]) -> None:
    text = profile.read_text()
    value = ", ".join(json.dumps(r) for r in roots)
    replacement = f'"roots" = [{value}]'
    new_text, count = re.subn(r'(?ms)^"roots" = \[[^\]]*\]', lambda _: replacement, text)
    if count != 1:
        raise ValueError(f'{profile}: expected one "roots" array')
    if tomllib.loads(new_text)['kernel']['prelink']['roots'] != roots:
        raise ValueError('wrong profile section')
    profile.write_text(new_text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--policy", type=Path, required=True)
    ap.add_argument("--phase", default="boot-min")
    ap.add_argument("--board", type=Path)
    ap.add_argument("--profile", type=Path)
    ap.add_argument("--write-profile", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument('--kernelcache', type=Path)
    args = ap.parse_args()
    policy = load_policy(args.policy)
    board = tomllib.loads(args.board.read_text()) if args.board else None
    roots, report = resolve_phase(policy, args.phase, board)
    if args.kernelcache:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'UniXNU/kits/XnuPrelink'))
        from prelink_auto import closure_audit
        audit = closure_audit(args.policy, args.phase, args.kernelcache)
        report.update(audit, roots=roots)
        if audit['blocked']:
            print(json.dumps(report, indent=2))
            return 1
    if args.write_profile:
        if not args.profile:
            ap.error("--write-profile needs --profile")
        update_profile(args.profile, roots)
        report["written"] = str(args.profile)
    print(json.dumps(report, indent=2) if args.json else "\n".join(roots))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
