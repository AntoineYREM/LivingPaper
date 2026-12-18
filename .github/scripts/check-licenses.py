#!/usr/bin/env python3
"""Fails when a Python dependency of the application (direct or transitive, development tools left out) has a license that is
not on the allowlist.

Run with the interpreter of the project, from backend/: `uv run python ../.github/scripts/check-licenses.py`. It starts
from the requirements of the package livingpaper, follows those of each dependency (with the extras asked, and the markers of
this machine), and reads the license each one declares: License-Expression, else the License field when it is a short
identifier, else the "License ::" classifiers. The allowlist holds permissive licenses that can be combined with the AGPL-3.0.
"""

import re
import sys
from importlib import metadata

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ALLOWED = {
    "MIT", "MIT-CMU", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "Unlicense", "CC0-1.0", "Zlib",
    "PSF-2.0", "Python-2.0", "MPL-2.0", "Unicode-3.0", "BlueOak-1.0.0", "MIT-0",
    "CNRI-Python",  # Part of the history of the license of Python, in regex: permissive.
    # Weak copyleft: a library used as it is may be combined with the AGPL-3.0 (pymssql and the FreeTDS inside its wheels).
    "LGPL-2.1-only", "LGPL-2.1-or-later",
}
# What the classifiers say, as SPDX identifiers.
CLASSIFIERS = {
    "License :: OSI Approved :: MIT License": "MIT",
    "License :: OSI Approved :: Apache Software License": "Apache-2.0",
    "License :: OSI Approved :: BSD License": "BSD-3-Clause",
    "License :: OSI Approved :: ISC License (ISCL)": "ISC",
    "License :: OSI Approved :: Python Software Foundation License": "PSF-2.0",
    "License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "License :: OSI Approved :: The Unlicense (Unlicense)": "Unlicense",
}
# Packages whose metadata say nothing usable. Each entry was checked by hand, for that version: reading the license file again
# is the price of an update.
CHECKED_BY_HAND: dict[tuple[str, str], str] = {
    ("sqlite-vec", "0.1.9"): "MIT OR Apache-2.0",  # License field: "MIT License, Apache License, Version 2.0" (dual license).
    ("tiktoken", "0.14.0"): "MIT",  # License field: the full text of the MIT license.
    ("pymssql", "2.4.8"): "LGPL-2.1-only",  # License field: the full text of the LGPL 2.1.
}


def license_of(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expression = (meta.get("License-Expression") or "").strip()
    if expression:
        return expression
    name = canonicalize_name(meta["Name"])
    if (name, dist.version) in CHECKED_BY_HAND:
        return CHECKED_BY_HAND[(name, dist.version)]
    field = (meta.get("License") or "").strip()
    if field and "\n" not in field and len(field) < 40 and ok(field):
        return field
    found = sorted({CLASSIFIERS[c] for c in meta.get_all("Classifier") or [] if c in CLASSIFIERS})
    if found:
        return " OR ".join(found)
    return f"UNKNOWN ({field[:60]!r})" if field else "UNKNOWN (no license declared)"


def ok(expression: str) -> bool:
    parts = [p for p in re.split(r"[()\s]+|\bOR\b|\bAND\b|\bWITH\b|\bor\b|\band\b", expression) if p]
    return bool(parts) and all(p in ALLOWED for p in parts)


def dependencies(root: str) -> dict[str, metadata.Distribution]:
    environment = default_environment()
    found: dict[str, metadata.Distribution] = {}
    waiting: list[tuple[str, frozenset[str]]] = [(root, frozenset())]
    seen: set[tuple[str, frozenset[str]]] = set()
    while waiting:
        name, extras = waiting.pop()
        if (name, extras) in seen:
            continue
        seen.add((name, extras))
        dist = metadata.distribution(name)
        found[canonicalize_name(name)] = dist
        for line in dist.requires or []:
            requirement = Requirement(line)
            wanted = requirement.marker is None or any(
                requirement.marker.evaluate({**environment, "extra": extra}) for extra in (extras or {""})
            )
            if wanted:
                waiting.append((canonicalize_name(requirement.name), frozenset(requirement.extras)))
    found.pop("livingpaper", None)
    return found


def main() -> int:
    wrong = []
    for name, dist in sorted(dependencies("livingpaper").items()):
        found = license_of(dist)
        if not ok(found):
            wrong.append(f"{name} {dist.version}: {found}")
    if wrong:
        print("Dependencies with a license that is not allowed, or not found:", *wrong, sep="\n  ")
        return 1
    print(f"{len(dependencies('livingpaper'))} Python dependencies, all with an allowed license.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
