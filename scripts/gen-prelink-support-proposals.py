#!/usr/bin/env python3
"""Turn unresolved prelink targets into reviewable native-support proposals.

This script intentionally emits no C stubs and never edits a fixture. A strict
prelink build must not turn an unresolved behavior gap into missing=0 by binding
a generated placeholder. Proposals are input for a reviewed implementation or a
separate diagnostic image only.
"""
import argparse
import json
from pathlib import Path


def classify(item, deny, allow):
    owners = " ".join(item.get("owners", {}))
    text = (owners + " " + " ".join(item.get("evidence", []))).lower()
    if item.get("kind") == "data":
        return "implement-data"
    if any(word in text for word in deny):
        return "implement-required"
    if any(word in text for word in allow):
        return "diagnostic-stub-proposal-only"
    return "implement"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--proposals", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--deny", default="crypto,security,memory,vm,storage,lock,thread,scheduler,bsd")
    ap.add_argument("--allow", default="telemetry,optional-debug,unused-io")
    args = ap.parse_args()
    data = json.loads(args.proposals.read_text())
    items = data.get("items", data if isinstance(data, list) else [])
    deny = [x for x in args.deny.split(",") if x]
    allow = [x for x in args.allow.split(",") if x]
    rows = []
    for item in items:
        if item.get("tier") not in ("D", "E"):
            continue
        rows.append({
            "original": item.get("original"),
            "kind": item.get("kind"),
            "owners": item.get("owners", {}),
            "refs": item.get("refs", 0),
            "action": classify(item, deny, allow),
            "native_symbol": item.get("native_symbol"),
            "note": "No auto-generated stub in strict builds; require reviewed implementation and ABI evidence.",
        })
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "native-support-plan.json").write_text(json.dumps(rows, indent=2) + "\n")
    lines = ["# Native support proposals", "",
             "Strict builds never link generated placeholders. Review each row before implementing.", "",
             "| original | kind | refs | owners | action |", "| --- | --- | ---: | --- | --- |"]
    for row in rows:
        owners = ", ".join(f"{k}({v})" for k, v in sorted(row["owners"].items()))
        lines.append(f"| {row['original']} | {row['kind']} | {row['refs']} | {owners} | {row['action']} |")
    (args.out_dir / "native-support-plan.md").write_text("\n".join(lines) + "\n")
    print(json.dumps({"proposals": len(rows)}, indent=2))


if __name__ == "__main__":
    main()
