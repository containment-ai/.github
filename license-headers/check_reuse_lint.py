#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Containment.ai LLC
# SPDX-License-Identifier: LicenseRef-Containment-Commercial
# AI-USE: see AI-POLICY.md — no AI training, no AI-assisted rewrite/reimplementation
"""Run `reuse lint` at the pinned version, and refuse to run any other.

SW-REQ-SC-014 (License Compliance Checking). The `reuse-lint` gate.

`reuse lint` is the REUSE 3.3 conformance check: every file has copyright and
licence information, every licence named has its text in LICENSES/, and no
expression is invalid. scripts/check_reuse_license_map.py and
scripts/check_headers.py check what `reuse lint` cannot see; neither replaces
it, and until this gate no workflow ran it.

The version is pinned (PINNED below, installed hash-locked from the lock file
next to this script, `requirements-reuse.txt`, or the repository's
`.github/requirements/requirements-reuse.txt`) because reuse and license-expression decide
which identifiers are valid. A different version can change the verdict with
no change to this repository, so a mismatch is exit 2, not a run.

Exit codes: 0 = compliant; 1 = `reuse lint` reported non-compliance (its
report is printed); 2 = reuse is missing, the wrong version, or did not run.

Exit 2 also when a PASS lacks reuse's file counts, or counts fewer files
than --min-files (anti-vacuity: a verdict over nothing is not a pass), and,
when reuse runs in this interpreter (no --reuse-cmd), when license-expression
or boolean.py differs from the version the lock file pins. Exit 1 requires a
complete pinned non-compliance report without read errors or unexpected stderr.

Run: python3 scripts/check_reuse_lint.py [--root DIR] [--reuse-cmd CMD] [--min-files N]
Install: pip install --require-hashes -r <that lock file>
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

PINNED = "6.2.0"
# reuse's verdict also depends on these two (they decide which SPDX identifiers
# and expressions are valid). Their versions are read from the hash-locked lock
# file and asserted in this interpreter, so a plain `pip install reuse==6.2.0`
# with a different closure is exit 2, not a PASS (Claude review W3, #2445).
CLOSURE = ("license-expression", "boolean.py")
LOCK_CANDIDATES = ("requirements-reuse.txt", "../.github/requirements/requirements-reuse.txt")


def install_hint() -> str:
    here = Path(__file__).resolve().parent
    for rel in LOCK_CANDIDATES:
        lock = (here / rel).resolve()
        if lock.is_file():
            return f"pip install --require-hashes -r {lock}"
    return f"pip install reuse=={PINNED} (hash-locked)"


def lock_file() -> Path | None:
    here = Path(__file__).resolve().parent
    for rel in LOCK_CANDIDATES:
        lock = (here / rel).resolve()
        if lock.is_file():
            return lock
    return None


def closure_mismatch() -> str | None:
    """None when this interpreter's closure matches the lock, else why not."""
    import importlib.metadata as md
    lock = lock_file()
    if lock is None:
        return "no lock file (requirements-reuse.txt) found next to the script"
    pins = {}
    for line in lock.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.-]+)==(\S+)", line.strip())
        if m:
            pins[m.group(1).lower()] = m.group(2)
    for name in CLOSURE:
        want = pins.get(name.lower())
        if want is None:
            return f"{lock} pins no {name}"
        try:
            have = md.version(name)
        except md.PackageNotFoundError:
            return f"{name} is not installed (lock pins {want})"
        if have != want:
            return f"{name} {have} installed, the lock pins {want}"
    return None


# The version must END the banner line: `6.2.0.dev1` or `6.2.0.post1` is a
# different build and must not satisfy the pin.
VERSION_RE = re.compile(r"\bversion\s+(\d+(?:\.\d+)+)\s*$")
# reuse's own population count. A PASS must carry both lines, and the smaller
# total must reach --min-files, or the verdict covers nothing (anti-vacuity).
SUMMARY_RE = re.compile(r"^\*\s*Files with (copyright|license) information:\s*(\d+)\s*/\s*(\d+)\s*$")

NONCOMPLIANT_LINE = (
    "Unfortunately, your project is not compliant with version 3.3 of the REUSE Specification :-("
)
# REUSE 6.2.0's project logger emits this warning when the license filename
# cannot be resolved; the same file is included in its non-compliance report.
BAD_LICENSE_WARNING = (
    "reuse.project - WARNING - Could not resolve SPDX License Identifier of "
    "{path}, resolving to {identifier}. Make sure the "
    "license is in the license list found at <https://spdx.org/licenses/> or that it starts "
    "with 'LicenseRef-', and that it has a file extension."
)
LICENSE_SUMMARY_FIELDS = (
    "Bad licenses", "Deprecated licenses", "Licenses without file extension",
    "Missing licenses", "Unused licenses", "Used licenses",
    "Read errors", "Invalid SPDX License Expressions",
)


def bad_license_paths(details: list[str], root: Path) -> dict[str, Path] | None:
    """Get unresolved identifier/path pairs from REUSE's first detail section."""
    heading = "# BAD LICENSES"
    if heading not in details:
        return {}
    if details[0] != heading or details.count(heading) != 1 or len(details) < 2:
        return None
    intro, *entries = details[1].split("\n")
    if intro != "The following licenses are not valid SPDX licenses:" or not entries:
        return None
    paths = {}
    for entry in entries:
        if not entry.startswith("* "):
            return None
        raw = entry[2:]
        path = Path(raw)
        if (str(path) != raw or root / "LICENSES" not in path.parents
                or ".." in path.parts or path.stem in paths):
            return None
        paths[path.stem] = path
    return paths


def noncompliance_report(stdout: str, stderr: str, root: Path) -> bool:
    """Require a completed pinned plain report, not just an ambiguous exit 1."""
    # REUSE delimits lines with LF; other Unicode separators can be in paths.
    lines = stdout.split("\n")
    markers = ("# SUMMARY", NONCOMPLIANT_LINE, "# RECOMMENDATIONS")
    if not stdout.endswith("\n\n") or any(lines.count(marker) != 1 for marker in markers):
        return False
    start, verdict, recommendations = (lines.index(marker) for marker in markers)
    if not start < verdict < recommendations or any(lines[verdict + 1:recommendations]):
        return False

    summary = [line for line in lines[start + 1:verdict] if line]
    if len(summary) != len(LICENSE_SUMMARY_FIELDS) + 2:
        return False
    fields = {}
    for key, line in zip(LICENSE_SUMMARY_FIELDS, summary):
        value = line.removeprefix(f"* {key}: ")
        if value == line or not value or (key not in {"Bad licenses", "Unused licenses"} and not value.strip()):
            return False
        fields[key] = value
    if fields["Read errors"] != "0" or not re.fullmatch(r"[0-9]+", fields["Invalid SPDX License Expressions"]):
        return False
    counts = [SUMMARY_RE.fullmatch(line) for line in summary[-2:]]
    if not all(counts) or {m.group(1) for m in counts} != {"copyright", "license"}:
        return False
    if len({m.group(3) for m in counts}) != 1:
        return False
    try:
        if any(int(m.group(2)) > int(m.group(3)) for m in counts):
            return False
    except ValueError:  # A malformed count can exceed Python's integer digit limit.
        return False

    details = "\n".join(lines[:start]).rstrip("\n").split("\n\n")
    bad_paths = bad_license_paths(details, root)
    if bad_paths is None:
        return False
    # Reproduce REUSE's summary rather than splitting on spaces or commas:
    # unresolved identifiers are file stems and can contain either.
    if fields["Bad licenses"] != (", ".join(sorted(bad_paths)) or "0"):
        return False
    unused = fields["Unused licenses"]
    if not unused.strip() and unused not in bad_paths:
        return False

    # A filename literally named "0.txt" is also printed as "0" in a
    # license list. Its corresponding detail section disambiguates that case.
    expected_fixes = [key[0].lower() + key[1:] for key in LICENSE_SUMMARY_FIELDS
                      if key != "Used licenses" and (fields[key] != "0" or (
                          key.endswith("licenses") and f"# {key.upper()}" in details))]
    if any(m.group(2) != m.group(3) for m in counts):
        expected_fixes.append("missing copyright/licensing information")
    fixes = []
    for line in lines[recommendations + 1:]:
        if m := re.fullmatch(r"\* Fix ([^:]+): \S.*", line):
            fixes.append(m.group(1))
        elif line and not (fixes and line.startswith("  ")):
            return False
    if not expected_fixes or fixes != expected_fixes:
        return False

    if stderr and not stderr.endswith("\n"):
        return False
    allowed_stderr = {BAD_LICENSE_WARNING.format(path=path, identifier=identifier)
                      for identifier, path in bad_paths.items()}
    return all(not line.strip() or line in allowed_stderr for line in stderr.split("\n"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--root", default=".", help="repository root (default: .)")
    ap.add_argument("--reuse-cmd", default=None,
                    help="command that runs reuse (default: this interpreter's `-m reuse`)")
    ap.add_argument("--min-files", metavar="N", type=int, default=1,
                    help="refuse a PASS (exit 2) when reuse counted fewer than N files (default: 1)")
    args = ap.parse_args(argv)
    if args.min_files < 1:
        print(f"check_reuse_lint: ERROR: --min-files must be >= 1, got {args.min_files}", file=sys.stderr)
        return 2
    cmd = shlex.split(args.reuse_cmd) if args.reuse_cmd else [sys.executable, "-m", "reuse"]
    root = str(Path(args.root).resolve())
    # The verdict line is English; pin the locale so it does not depend on the
    # shell (reuse ships translations).
    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "LANGUAGE": "en"}

    try:
        ver = subprocess.run(cmd + ["--version"], capture_output=True, text=True, timeout=120, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"check_reuse_lint: ERROR: cannot run reuse ({exc}). Install it: {install_hint()}", file=sys.stderr)
        return 2
    # Search every line: a warning printed ahead of the banner must not turn the
    # gate permanently red. The LAST banner-shaped line wins.
    lines = (ver.stdout + "\n" + ver.stderr).splitlines()
    banners = [m for line in lines if (m := VERSION_RE.search(line.strip()))]
    m = banners[-1] if banners else None
    if ver.returncode != 0 or not m:
        first = next((l for l in lines if l.strip()), "")
        print(f"check_reuse_lint: ERROR: reuse is not installed or did not report a version "
              f"(rc {ver.returncode}: {first[:120]!r}). Install it: {install_hint()}", file=sys.stderr)
        return 2
    if m.group(1) != PINNED:
        print(f"check_reuse_lint: ERROR: reuse {m.group(1)} found, the gate is pinned to {PINNED}. "
              f"Install it: {install_hint()}", file=sys.stderr)
        return 2
    if args.reuse_cmd is None:
        # The closure check needs the interpreter that runs reuse, which is this
        # one by default. --reuse-cmd (a test hook) names some other process.
        why = closure_mismatch()
        if why:
            print(f"check_reuse_lint: ERROR: {why}. Install the locked closure: {install_hint()}", file=sys.stderr)
            return 2

    try:
        lint = subprocess.run(cmd + ["--root", root, "lint"], capture_output=True, text=True, timeout=1800, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"check_reuse_lint: ERROR: reuse lint did not complete ({exc})", file=sys.stderr)
        return 2
    out = lint.stdout + lint.stderr
    if lint.returncode == 0 and "Congratulations!" in out:
        summary = [l for l in out.splitlines() if l.startswith("* Files with")]
        counts = {m.group(1): int(m.group(3)) for l in out.splitlines() if (m := SUMMARY_RE.match(l.strip()))}
        if set(counts) != {"copyright", "license"}:
            print(out[-4000:], file=sys.stderr)
            print("check_reuse_lint: ERROR: reuse lint passed without its file counts; "
                  "refusing a verdict whose population is unknown", file=sys.stderr)
            return 2
        if min(counts.values()) < args.min_files:
            print(f"check_reuse_lint: ERROR: reuse lint counted {min(counts.values())} files, below the "
                  f"floor of {args.min_files}: refusing a verdict over a population this small", file=sys.stderr)
            return 2
        print("check_reuse_lint: reuse " + PINNED + " lint PASS; " + "; ".join(s[2:] for s in summary))
        return 0
    if lint.returncode == 1 and noncompliance_report(lint.stdout, lint.stderr, Path(root)):
        print(lint.stdout, end="")
        sys.stderr.write(lint.stderr)
        print("check_reuse_lint: reuse lint FAIL (REUSE 3.3 non-compliance, report above)", file=sys.stderr)
        return 1
    # Any other outcome (a crash, partial report, unexpected stderr) is not a verdict.
    print(out[-4000:], file=sys.stderr)
    print(f"check_reuse_lint: ERROR: reuse lint returned rc {lint.returncode} without a verdict", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
