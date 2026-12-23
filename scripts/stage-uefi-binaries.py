#!/usr/bin/env python3
"""Stage the vendor DXE binaries the annibale UEFI package expects.

The stock K90 Mu-Silicium build links `Binaries/annibale` to the upstream
`dodge` (SM8750) directory; Device-Binaries has no annibale folder.
Runs as a firmware preflight with UNIXNU_UEFI pointing at the UEFI checkout.
"""
import os
from pathlib import Path

uefi = Path(os.environ["UNIXNU_UEFI"])
binaries = uefi / "Binaries"
target = binaries / "annibale"
source = binaries / "dodge"
if target.is_symlink() or target.exists():
    raise SystemExit(0)
if not source.is_dir():
    raise SystemExit(f"missing {source}; initialize the Binaries submodule first")
target.symlink_to("dodge", target_is_directory=True)
print(f"linked {target} -> dodge")
