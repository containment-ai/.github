#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Containment.ai LLC
# SPDX-License-Identifier: LicenseRef-Containment-Commercial
# AI-USE: see AI-POLICY.md — no AI training, no AI-assisted rewrite/reimplementation
# REUSE-IgnoreStart (fixtures below quote header tags; the header above is outside it)
"""Fail-closed tests for scripts/check_reuse_lint.py.

SW-REQ-SC-014. The wrapper must never report a pass it did not measure:

  * reuse absent, the wrong version, or no version line  -> exit 2
  * reuse exits 0 without its compliance line            -> exit 2
  * a PASS without its file counts, or below --min-files  -> exit 2
  * license-expression / boolean.py differ from the lock   -> exit 2
  * a REAL reuse run on a tree with a missing licence    -> exit 1
  * CONTROL: a real run on a compliant tree              -> exit 0
  * REPOSITORY: a real run on this repository            -> exit 0

The real-run arms need reuse installed at the pinned version in this
interpreter. They FAIL rather than skip when it is absent, so the gate cannot
silently stop measuring (install: .github/requirements/requirements-reuse.txt).

Run: python3 scripts/test_check_reuse_lint.py
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO = SCRIPTS.parent
WRAPPER = SCRIPTS / "check_reuse_lint.py"

COMPLIANT_REUSE = """\
version = 1

[[annotations]]
path = "**"
SPDX-FileCopyrightText = "2026 Containment.ai LLC"
SPDX-License-Identifier = "LicenseRef-Test"
"""


# What a real `reuse lint` PASS prints: its population counts, then the verdict.
PASS_OUT = ("* Files with copyright information: 5 / 5\n"
            "* Files with license information: 5 / 5\n\n"
            "Congratulations! Your project is compliant with version 3.3 of the REUSE Specification :-)")


# Complete pinned-format synthetic non-compliance; no repository is scanned.
FAIL_OUT = ("# SUMMARY\n\n"
            "* Bad licenses: 0\n"
            "* Deprecated licenses: 0\n"
            "* Licenses without file extension: 0\n"
            "* Missing licenses: 0\n"
            "* Unused licenses: 0\n"
            "* Used licenses: LicenseRef-Test\n"
            "* Read errors: 0\n"
            "* Invalid SPDX License Expressions: 0\n"
            "* Files with copyright information: 0 / 5\n"
            "* Files with license information: 5 / 5\n\n"
            "Unfortunately, your project is not compliant with version "
            "3.3 of the REUSE Specification :-(\n\n\n"
            "# RECOMMENDATIONS\n\n* Fix missing copyright/licensing information: Example.\n\n")


def isolated_env(home: Path | None = None) -> dict[str, str]:
    """No global/system git config, as in test_check_headers.py: the verdict must
    depend on the fixture only (templateDir hooks, autocrlf and defaultBranch
    otherwise participate)."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
           "GIT_CONFIG_NOSYSTEM": "1"}
    if home is not None:
        env["HOME"] = str(home)
    return env


def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(WRAPPER), *args], capture_output=True, text=True, env=env)


class FakeReuse(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="fake-reuse-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def fake(self, version_line: str, lint_rc: int = 0, lint_out: str = "", lint_err: str = "") -> str:
        p = self.dir / "fake_reuse.py"
        p.write_text(
            "import sys\n"
            "if '--version' in sys.argv:\n"
            f"    print({version_line!r}); sys.exit(0)\n"
            f"sys.stdout.write({lint_out!r}); sys.stderr.write({lint_err!r}); sys.exit({lint_rc})\n",
            encoding="utf-8",
        )
        return f"{shlex.quote(sys.executable)} {shlex.quote(str(p))}"

    def test_locale_is_pinned_for_the_verdict(self) -> None:
        # A fake that prints a translated banner unless the wrapper pins the locale.
        p = self.dir / "fake_locale.py"
        p.write_text(
            "import os, sys\n"
            "if '--version' in sys.argv:\n"
            "    print('reuse, version 6.2.0'); sys.exit(0)\n"
            "print('* Files with copyright information: 5 / 5')\n"
            "print('* Files with license information: 5 / 5')\n"
            "print('Congratulations!' if os.environ.get('LC_ALL') == 'C' else 'Herzlichen Glückwunsch!')\n",
            encoding="utf-8")
        r = run("--reuse-cmd", f"{shlex.quote(sys.executable)} {shlex.quote(str(p))}")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_missing_reuse_exits_2(self) -> None:
        self.assertEqual(run("--reuse-cmd", str(self.dir / "no-such-reuse")).returncode, 2)

    def test_wrong_version_exits_2(self) -> None:
        r = run("--reuse-cmd", self.fake("reuse, version 6.1.0", 0, PASS_OUT))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("pinned to 6.2.0", r.stderr)

    def test_no_version_line_exits_2(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.fake("", 0, PASS_OUT)).returncode, 2)

    def test_rc0_without_verdict_exits_2(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0", 0, "")).returncode, 2)

    def test_crash_rc_exits_2(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0", 3, "boom")).returncode, 2)

    def test_dev_build_of_the_pinned_version_exits_2(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0.dev1", 0, PASS_OUT)).returncode, 2)

    def test_post_release_of_the_pinned_version_exits_2(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0.post1", 0, PASS_OUT)).returncode, 2)

    def test_warning_line_before_the_banner_is_tolerated(self) -> None:
        r = run("--reuse-cmd", self.fake("DeprecationWarning: something\nreuse, version 6.2.0", 0, PASS_OUT))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_lint_failure_exits_1(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0", 1, FAIL_OUT)).returncode, 1)


    def crashing_reuse(self, prefix: str = "") -> str:
        p = self.dir / "crashing_reuse.py"
        p.write_text("import sys\n"
                     "if '--version' in sys.argv:\n"
                     "    print('reuse, version 6.2.0'); sys.exit(0)\n"
                     f"print({prefix!r})\n"
                     "raise RuntimeError('synthetic REUSE crash')\n", encoding="utf-8")
        return f"{shlex.quote(sys.executable)} {shlex.quote(str(p))}"

    def gated_reuse(self, mode: str, cmd: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPTS / "gate_mode.py"),
                               "--mode", mode, str(WRAPPER), "--reuse-cmd", cmd, *args],
                              capture_output=True, text=True)

    def test_child_crash_exit_one_is_not_findings(self) -> None:
        r = run("--reuse-cmd", self.crashing_reuse())
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("synthetic REUSE crash", r.stderr)
        self.assertNotIn("lint FAIL (REUSE", r.stderr)

    def test_exit_one_without_output_is_not_findings(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0", 1)).returncode, 2)

    def test_unknown_exit_one_output_is_not_findings(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0", 1, "not compliant")).returncode, 2)

    def test_incomplete_noncompliance_report_is_not_findings(self) -> None:
        for report in (FAIL_OUT.replace("# SUMMARY", ""),
                       FAIL_OUT.replace("# RECOMMENDATIONS", ""),
                       FAIL_OUT.replace("* Used licenses: LicenseRef-Test\n", ""),
                       FAIL_OUT.replace("* Files with license information: 5 / 5\n", ""),
                       FAIL_OUT.replace("* Fix missing copyright/licensing information: Example.\n", ""),
                       FAIL_OUT.rstrip()):
            with self.subTest(report=report):
                self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0", 1, report)).returncode, 2)

    def test_inconsistent_noncompliance_counts_are_not_findings(self) -> None:
        for report in (FAIL_OUT.replace("license information: 5 / 5", "license information: 5 / 6"),
                       FAIL_OUT.replace("license information: 5 / 5", "license information: 6 / 5"),
                       FAIL_OUT.replace("# SUMMARY", "# SUMMARY\n# SUMMARY"),
                       FAIL_OUT.replace("* Files with license information: 5 / 5", "* Files with license information: 5 / 5\n* Files with license information: 5 / 5")):
            with self.subTest(report=report):
                self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0", 1, report)).returncode, 2)

    def test_child_crash_after_complete_report_is_not_findings(self) -> None:
        self.assertEqual(run("--reuse-cmd", self.crashing_reuse(FAIL_OUT)).returncode, 2)

    def test_report_mode_does_not_downgrade_child_crash(self) -> None:
        r = self.gated_reuse("report", self.crashing_reuse())
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("::warning::", r.stdout)

    def test_enforce_mode_still_fails_child_crash(self) -> None:
        self.assertEqual(self.gated_reuse("enforce", self.crashing_reuse()).returncode, 2)

    def test_complete_noncompliance_is_reported_in_report_mode(self) -> None:
        r = self.gated_reuse("report", self.fake("reuse, version 6.2.0", 1, FAIL_OUT))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("::warning::", r.stdout)

    def test_complete_noncompliance_still_fails_enforce_mode(self) -> None:
        self.assertEqual(self.gated_reuse("enforce", self.fake("reuse, version 6.2.0", 1, FAIL_OUT)).returncode, 1)

    def test_noncompliance_does_not_apply_the_pass_population_floor(self) -> None:
        r = run("--min-files", "10", "--reuse-cmd", self.fake("reuse, version 6.2.0", 1, FAIL_OUT))
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_unexpected_diagnostics_and_read_errors_are_not_findings(self) -> None:
        for out, err in ((FAIL_OUT, "reuse.project - WARNING - unknown diagnostic\n"),
                         (FAIL_OUT, "reuse.project - ERROR - could not scan files\n"),
                         (FAIL_OUT.replace("Read errors: 0", "Read errors: 1"), "")):
            with self.subTest(err=err, out=out):
                r = self.gated_reuse("report", self.fake("reuse, version 6.2.0", 1, out, err))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertNotIn("::warning::", r.stdout)

    def test_recognized_warning_needs_corroboration_and_no_other_diagnostics(self) -> None:
        path = (self.dir / "LICENSES/Not-An-SPDX-Id.txt").resolve()
        warning = (f"reuse.project - WARNING - Could not resolve SPDX License Identifier of {path}, "
                   "resolving to Not-An-SPDX-Id. Make sure the license is in the license list found at "
                   "<https://spdx.org/licenses/> or that it starts with 'LicenseRef-', and that it has a file extension.\n")
        report = (f"# BAD LICENSES\n\nThe following licenses are not valid SPDX licenses:\n* {path}\n\n"
                  + FAIL_OUT.replace("Bad licenses: 0", "Bad licenses: Not-An-SPDX-Id")
                  .replace("* Fix missing copyright/", "* Fix bad licenses: Example.\n* Fix missing copyright/"))
        cases = [(report, warning, 1), (FAIL_OUT, warning, 2),
                 (report, warning + "reuse.project - ERROR - could not scan files\n", 2),
                 (report, warning.replace("Not-An-SPDX-Id.txt", "Unreported.txt"), 2)]
        for out, err, want in cases:
            with self.subTest(err=err, want=want):
                r = run("--root", str(self.dir), "--reuse-cmd", self.fake("reuse, version 6.2.0", 1, out, err))
                self.assertEqual(r.returncode, want, r.stdout + r.stderr)
                self.assertIn("Could not resolve SPDX License Identifier", r.stdout + r.stderr)
                self.assertEqual("check_reuse_lint: reuse lint FAIL" in r.stderr, want == 1)

    def test_bad_license_detail_must_agree_with_the_summary(self) -> None:
        path = self.dir.resolve() / "LICENSES/Draft.txt"
        warning = (f"reuse.project - WARNING - Could not resolve SPDX License Identifier of {path}, "
                   "resolving to Draft. Make sure the license is in the license list found at "
                   "<https://spdx.org/licenses/> or that it starts with 'LicenseRef-', and that it has a file extension.\n")
        report = (f"# BAD LICENSES\n\nThe following licenses are not valid SPDX licenses:\n* {path}\n\n"
                  + FAIL_OUT.replace("Bad licenses: 0", "Bad licenses: Draft")
                  .replace("* Fix missing copyright/", "* Fix bad licenses: Example.\n* Fix missing copyright/"))
        for summary, report_rc, enforce_rc in (("Draft", 0, 1), ("Other", 2, 2), ("0", 2, 2),
                                               ("Draft, Other", 2, 2)):
            out = report.replace("* Bad licenses: Draft\n", f"* Bad licenses: {summary}\n")
            for mode, want in (("report", report_rc), ("enforce", enforce_rc)):
                with self.subTest(summary=summary, mode=mode):
                    r = self.gated_reuse(mode, self.fake("reuse, version 6.2.0", 1, out, warning),
                                         "--root", str(self.dir))
                    self.assertEqual(r.returncode, want, r.stdout + r.stderr)
                    self.assertEqual("::warning::reuse lint" in r.stdout, want == 0)

    # Anti-vacuity (Claude review of #2445 at 5729be15, W1).
    def test_reuse_lint_pass_without_file_counts_exits_2(self) -> None:
        r = run("--reuse-cmd", self.fake("reuse, version 6.2.0", 0, "Congratulations!"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("without its file counts", r.stderr)

    def test_reuse_lint_pass_below_min_files_exits_2(self) -> None:
        r = run("--min-files", "6", "--reuse-cmd", self.fake("reuse, version 6.2.0", 0, PASS_OUT))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("below the floor of 6", r.stderr)

    def test_reuse_lint_pass_at_min_files_passes(self) -> None:
        r = run("--min-files", "5", "--reuse-cmd", self.fake("reuse, version 6.2.0", 0, PASS_OUT))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_reuse_lint_one_count_missing_exits_2(self) -> None:
        out = PASS_OUT.replace("* Files with license information: 5 / 5\n", "")
        self.assertEqual(run("--reuse-cmd", self.fake("reuse, version 6.2.0", 0, out)).returncode, 2)

    def test_reuse_lint_zero_min_files_exits_2(self) -> None:
        r = run("--min-files", "0", "--reuse-cmd", self.fake("reuse, version 6.2.0", 0, PASS_OUT))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


class Closure(unittest.TestCase):
    """Claude review W3 at b4706986: license-expression and boolean.py decide the
    verdict too, so their versions are asserted against the lock at gate time."""

    def setUp(self) -> None:
        sys.path.insert(0, str(SCRIPTS))
        self.addCleanup(sys.path.remove, str(SCRIPTS))
        # No __pycache__ in the checked repository: a .pyc left behind is an
        # unlicensed file to reuse lint (the org copy's repo does not ignore it).
        prev, sys.dont_write_bytecode = sys.dont_write_bytecode, True
        try:
            import check_reuse_lint
        finally:
            sys.dont_write_bytecode = prev
        self.mod = check_reuse_lint
        lock = self.mod.lock_file()
        self.assertIsNotNone(lock)
        self.pins = {}
        for line in lock.read_text(encoding="utf-8").splitlines():
            name, _, rest = line.strip().partition("==")
            if rest:
                self.pins[name.lower()] = rest.split()[0]

    def patched(self, versions: dict[str, str | None]):
        import importlib.metadata as md
        def version(name: str) -> str:
            v = versions.get(name)
            if v is None:
                raise md.PackageNotFoundError(name)
            return v
        return mock.patch("importlib.metadata.version", side_effect=version)

    def test_reuse_lint_locked_closure_is_accepted(self) -> None:
        with self.patched({n: self.pins[n.lower()] for n in self.mod.CLOSURE}):
            self.assertIsNone(self.mod.closure_mismatch())

    def test_reuse_lint_other_license_expression_is_refused(self) -> None:
        v = {n: self.pins[n.lower()] for n in self.mod.CLOSURE}
        v["license-expression"] = "0.0.1"
        with self.patched(v):
            self.assertIn("license-expression 0.0.1 installed", self.mod.closure_mismatch() or "")

    def test_reuse_lint_missing_boolean_py_is_refused(self) -> None:
        v = {n: self.pins[n.lower()] for n in self.mod.CLOSURE}
        v["boolean.py"] = None
        with self.patched(v):
            self.assertIn("boolean.py is not installed", self.mod.closure_mismatch() or "")

    def test_reuse_lint_missing_lock_file_is_refused(self) -> None:
        with mock.patch.object(self.mod, "lock_file", return_value=None):
            self.assertIn("no lock file", self.mod.closure_mismatch() or "")


class RealReuse(unittest.TestCase):
    def tree(self, files: dict[str, str]) -> Path:
        root = Path(tempfile.mkdtemp(prefix="reuse-lint-"))
        self.addCleanup(shutil.rmtree, root, True)
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        self.env = isolated_env(root)
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=self.env)
        return root

    def test_control_compliant_tree_passes(self) -> None:
        root = self.tree({"REUSE.toml": COMPLIANT_REUSE, "LICENSES/LicenseRef-Test.txt": "test licence\n",
                          "a.py": "print(1)\n"})
        r = run("--root", str(root), env=self.env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_missing_licence_text_fails(self) -> None:
        root = self.tree({"REUSE.toml": COMPLIANT_REUSE, "a.py": "print(1)\n"})
        r = run("--root", str(root), env=self.env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_unlicensed_file_fails(self) -> None:
        root = self.tree({"LICENSES/LicenseRef-Test.txt": "test licence\n", "a.py": "print(1)\n"})
        r = run("--root", str(root), env=self.env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)

    def test_this_repository_passes(self) -> None:
        # A floor any real repository clears (the org copy of this file runs it
        # on a 16-file repository); the gate's own floor is in run-prepush-gates.sh.
        r = run("--root", str(REPO), "--min-files", "10")
        self.assertEqual(r.returncode, 0, r.stdout[-4000:] + r.stderr)

    def dep5_fixture(self, paragraphs: str, files: dict[str, str]) -> Path:
        header = """\
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: Local REUSE test fixture

"""
        root = self.tree({**files, ".reuse/dep5": header + paragraphs})
        for key in ("_SUPPRESS_DEP5_WARNING", "PYTHONWARNINGS"):
            self.env.pop(key, None)
        return root

    def dep5_tree(self, *, uncovered: bool = False) -> Path:
        files = {"LICENSES/LicenseRef-Test.txt": "test licence\n", "a.py": "print(1)\n"}
        if uncovered:
            files["bare.py"] = "print(2)\n"
        return self.dep5_fixture("""\
Files: a.py
Copyright: 2026 Local test fixture
License: LicenseRef-Test
""", files)

    def reuse(self, root: Path, *command: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "reuse", "--root", str(root), *command],
                              env={**self.env, "LC_ALL": "C", "LANG": "C", "LANGUAGE": "en"},
                              capture_output=True, text=True)

    def lint_json(self, root: Path, expected: int) -> dict:
        result = self.reuse(root, "lint", "--json")
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["reuse_tool_version"], "6.2.0")
        self.assertEqual(report["non_compliant"]["read_errors"], [], result.stderr)
        return report

    @staticmethod
    def resolved_metadata(report: dict) -> dict[str, tuple[set[str], set[str]]]:
        return {
            file["path"]: ({entry["value"] for entry in file["spdx_expressions"]},
                           {entry["value"] for entry in file["copyrights"]})
            for file in report["files"]
        }

    def convert_dep5(self, root: Path) -> None:
        r = self.reuse(root, "convert-dep5")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((root / "REUSE.toml").is_file())
        self.assertFalse((root / ".reuse/dep5").exists())
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, env=self.env)

    def gated(self, root: Path, mode: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPTS / "gate_mode.py"),
                               "--mode", mode, str(WRAPPER), "--root", str(root)],
                              env=self.env, capture_output=True, text=True)

    def test_dep5_conversion_preserves_compliance_and_findings(self) -> None:
        for expected, counts in ((0, "1 / 1"), (1, "1 / 2")):
            with self.subTest(noncompliant=bool(expected)):
                root = self.dep5_tree(uncovered=expected == 1)
                before = self.reuse(root, "lint")
                self.assertEqual(before.returncode, expected, before.stdout + before.stderr)
                self.assertIn("PendingDeprecationWarning: '.reuse/dep5' is deprecated", before.stderr)
                for field in ("copyright", "license"):
                    self.assertIn(f"* Files with {field} information: {counts}\n", before.stdout)
                self.assertIn("* Read errors: 0\n", before.stdout)
                before_metadata = self.resolved_metadata(self.lint_json(root, expected))
                expected_metadata = {
                    "a.py": ({"LicenseRef-Test"}, {"SPDX-FileCopyrightText: 2026 Local test fixture"}),
                }
                if expected:
                    expected_metadata["bare.py"] = (set(), set())
                self.assertEqual(before_metadata, expected_metadata)
                before_report = self.gated(root, "report")
                self.assertEqual(before_report.returncode, 2 if expected else 0,
                                 before_report.stdout + before_report.stderr)
                self.assertNotIn("::warning::", before_report.stdout)
                self.convert_dep5(root)
                after = self.reuse(root, "lint")
                self.assertEqual(after.returncode, expected, after.stdout + after.stderr)
                self.assertEqual(after.stderr, "")
                self.assertEqual(after.stdout, before.stdout)
                self.assertEqual(self.resolved_metadata(self.lint_json(root, expected)), before_metadata)
                for mode, rc in (("report", 0), ("enforce", expected)):
                    r = self.gated(root, mode)
                    self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
                    self.assertEqual("::warning::" in r.stdout, mode == "report" and expected == 1)

    def test_dep5_conversion_can_change_per_file_metadata_while_lint_stays_green(self) -> None:
        root = self.dep5_fixture("""\
Files: a?.py
Copyright: 2025 DEP5 fixture
License: LicenseRef-Test AND LicenseRef-Other
""", {
            "ab.py": "# SPDX-FileCopyrightText: 2026 Header fixture\n"
                     "# SPDX-License-Identifier: LicenseRef-Test OR LicenseRef-Other\n"
                     "print(1)\n",
            "LICENSES/LicenseRef-Test.txt": "test licence\n",
            "LICENSES/LicenseRef-Other.txt": "other test licence\n",
        })
        before = self.lint_json(root, 0)
        self.convert_dep5(root)
        after = self.lint_json(root, 0)
        self.assertEqual(before["summary"], after["summary"])
        self.assertTrue(after["summary"]["compliant"])
        self.assertEqual(after["summary"]["files_total"], 1)
        # DEP5 treats '?' as a wildcard; the generated TOML treats it literally.
        # The header keeps both identifiers in use even after the AND expression is lost.
        self.assertEqual(self.resolved_metadata(before), {
            "ab.py": ({"LicenseRef-Test AND LicenseRef-Other", "LicenseRef-Test OR LicenseRef-Other"},
                      {"SPDX-FileCopyrightText: 2025 DEP5 fixture", "SPDX-FileCopyrightText: 2026 Header fixture"}),
        })
        self.assertEqual(self.resolved_metadata(after), {
            "ab.py": ({"LicenseRef-Test OR LicenseRef-Other"}, {"SPDX-FileCopyrightText: 2026 Header fixture"}),
        })

    def test_dep5_conversion_leaves_license_prose_for_separate_review(self) -> None:
        inline = "Inline synthetic licence text."
        standalone = "Stand-alone synthetic licence text."
        root = self.dep5_fixture(f"""\
Files: a.py
Copyright: 2026 Local test fixture
License: LicenseRef-Test
 {inline}

Files: b.py
Copyright: 2026 Local test fixture
License: LicenseRef-Other

License: LicenseRef-Other
 {standalone}
""", {
            "a.py": "print(1)\n",
            "b.py": "print(2)\n",
            "LICENSES/LicenseRef-Test.txt": inline + "\n",
            "LICENSES/LicenseRef-Other.txt": standalone + "\n",
        })
        before = self.resolved_metadata(self.lint_json(root, 0))
        self.assertEqual(before, {
            "a.py": ({"LicenseRef-Test"}, {"SPDX-FileCopyrightText: 2026 Local test fixture"}),
            "b.py": ({"LicenseRef-Other"}, {"SPDX-FileCopyrightText: 2026 Local test fixture"}),
        })
        self.convert_dep5(root)
        toml = root / "REUSE.toml"
        generated = toml.read_text(encoding="utf-8")
        self.assertNotIn(standalone, generated)
        self.assertEqual(tomllib.loads(generated)["annotations"][0]["SPDX-License-Identifier"],
                         "LicenseRef-Test\n " + inline)
        # This fixture already has exact copies of both texts in LICENSES/.
        # Restore just the original expression to the generated annotation.
        toml.write_text(generated.replace(r"\n " + inline, "", 1), encoding="utf-8")
        self.assertEqual(self.resolved_metadata(self.lint_json(root, 0)), before)
        self.assertEqual((root / "LICENSES/LicenseRef-Test.txt").read_text(encoding="utf-8"), inline + "\n")
        self.assertEqual((root / "LICENSES/LicenseRef-Other.txt").read_text(encoding="utf-8"), standalone + "\n")

    def test_dep5_conversion_does_not_downgrade_read_errors(self) -> None:
        root = self.dep5_tree(uncovered=True)
        # REUSE reads this existing sidecar instead of a.py. Opening a directory
        # fails regardless of the process's privileges, unlike chmod-based tests.
        (root / "a.py.license").mkdir()
        for migrated in (False, True):
            with self.subTest(migrated=migrated):
                if migrated:
                    self.convert_dep5(root)
                raw = self.reuse(root, "lint")
                self.assertEqual(raw.returncode, 1, raw.stdout + raw.stderr)
                self.assertIn("* Read errors: 1\n", raw.stdout)
                self.assertIn("reuse.report - ERROR - Could not read", raw.stderr)
                self.assertIn("IsADirectoryError", raw.stderr)
                self.assertEqual("PendingDeprecationWarning" in raw.stderr, not migrated)
                for mode in ("report", "enforce"):
                    r = self.gated(root, mode)
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                    self.assertNotIn("::warning::", r.stdout)
                    self.assertIn("reuse.report - ERROR - Could not read", r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=1)
# REUSE-IgnoreEnd
