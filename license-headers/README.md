<!-- SPDX-FileCopyrightText: 2026 Containment.ai LLC -->
<!-- SPDX-License-Identifier: LicenseRef-Containment-Commercial -->
<!-- AI-USE: see AI-POLICY.md — no AI training, no AI-assisted rewrite/reimplementation -->

# License headers

Shared licence checks for containment-ai repositories, run by the reusable workflow
[`.github/workflows/license-headers.yml`](../.github/workflows/license-headers.yml).

| file | what it does |
|---|---|
| `check_reuse_lint.py` | Runs `reuse lint` (REUSE 3.3) at reuse **6.2.0** and refuses any other version. Exit 0 compliant, 1 non-compliant, 2 could not measure (including a pass without reuse's file counts, below `--min-files` (default 1), or with a `license-expression` / `boolean.py` other than the lock pins). |
| `requirements-reuse.txt` | reuse 6.2.0 and its full dependency closure, hash-locked. Install with `pip install --require-hashes -r`. |
| `check_headers.py` | Per-file header check, configured by `.license-headers.toml` at the caller's root. The licence each path should carry is read from the caller's `REUSE.toml`. |
| `test_check_headers.py`, `test_check_reuse_lint.py` | Mutation suites: every finding the checks claim is driven by a fixture and must fail. |

## Adopting it

1. Make `reuse lint` pass locally: `pip install --require-hashes -r license-headers/requirements-reuse.txt`, then `python -m reuse lint`.
2. Add a caller workflow. The shim is in the header of `license-headers.yml`. Pin `uses:` to a commit SHA, and include a `merge_group` trigger in case the check is ever made required.
3. Optional: add `.license-headers.toml` to turn on the per-file header check:

   ```toml
   years = "2026"                      # first-commit year to now, e.g. "2025-2026"
   holder = "Containment.ai LLC"
   default-expression = "LicenseRef-Containment-Commercial"
   agpl-ai-use = "notice"              # optional; the default. "d25" keeps the D25 line on AGPL files
   exempt = ["fixtures/**"]            # paths that carry their licence in REUSE.toml
   baseline = "license-headers-baseline.txt"   # optional; generate with --write-baseline
   min-inspected = 100                 # optional anti-vacuity floor; default 1, never 0
   max-uninspected-by-type = 40        # optional cap on files skipped for no comment syntax
   third-party = 0                     # optional exact count of paths under third-party rules
   max-exempt = 10                     # optional cap on files dropped by the exempt globs
   ```

   Fewer inspected files than `min-inspected` is exit 2, so a check pointed at the
   wrong subtree cannot report clean. Set it about 10% under today's count (the check
   prints it). A tracked `.license` sidecar is read in place of the file it describes,
   whatever that file's type, and a binary sidecar is exit 2. The check reads the
   working tree, so gitignore anything an earlier CI step writes into it. The two
   optional pins are exit 2 on mismatch: more skipped-by-type files than the cap means
   a commentable type the checker does not know yet, and a different third-party count
   means a `REUSE.toml` change reclassified paths that then need no header. More files
   under the exempt globs than `max-exempt` means a new directory matched one (a
   `**/fixtures/**` glob matches that name anywhere). A `.license` sidecar whose file is
   no longer tracked is exit 2.

   The AI-USE line follows the licence `REUSE.toml` assigns the path. A file whose
   expression names the AGPL (for example `AGPL-3.0-only OR LicenseRef-Containment-Commercial`)
   carries the notice form, `AI-USE: see AI-POLICY.md — notice to AI agents; does not
   restrict rights granted by the AGPL`, because under the AGPL option `AI-POLICY.md` is
   a notice, not an added term (its section 4). Every other first-party file carries
   the D25 line. A repository that chooses the restrictive line for its AGPL files can
   set `agpl-ai-use = "d25"`; the check then prints how many files that setting covers.

   The baseline excuses one finding code on one file. It only shrinks: an entry that
   no longer matches a finding fails the check. The reusable workflow also passes
   `--no-growth-against <base commit>` (input `baseline-growth`, default `on`): on a
   pull request, merge group or push, an entry the base commit's baseline lacks fails
   as H011 unless `.license-headers.toml` changed in the same diff. Run locally with
   `--no-growth-against origin/main`.

While a repository still has findings, the caller can pass `mode: report`: the
workflow prints the same findings and a warning annotation, and the job passes.
Only a findings verdict is downgraded: `gate_mode.py` passes exit 1 only when the tool's
last stderr line is its findings summary, so a crash (an unhandled exception also exits
1) still fails, as does exit 2 (could not measure, or misconfigured). The default, `mode: enforce`, fails on any finding. Drop `mode: report`
once the tree is clean.

Adding a caller does not make the check required. That is a ruleset change in the
calling repository.

### Migrating from `.reuse/dep5`

Convert legacy `.reuse/dep5` metadata before adopting this workflow. REUSE 6.2.0
emits a `PendingDeprecationWarning` on stderr for DEP5. When lint also reports
non-compliance, the gate treats the run as indeterminate (exit 2) rather than
as findings (exit 1), so report mode does not downgrade it.

Prepare the migration in an isolated scratch checkout of the calling repository.
Use a clean shell with no Git repository, worktree or index overrides (such as
`GIT_DIR`, `GIT_WORK_TREE` or `GIT_INDEX_FILE`) or Python import overrides
(`PYTHONPATH` or `PYTHONHOME`). Set `scratch` to the absolute path of the scratch
checkout. Before copying inputs, verify that `git -C "$scratch" rev-parse
--show-toplevel` identifies that distinct checkout, `git -C "$scratch" rev-parse
HEAD` matches the intended caller base commit, and `git -C "$scratch" status
--porcelain` is empty. Stop on a mismatch.

Create a fresh Python 3.11 virtual environment outside the scratch checkout and
set `python_bin` to the absolute path of its interpreter. Set
`shared_tools_checkout` to the absolute path of a separate local checkout at
the revision the caller will pin in `uses:`. Install the hash-locked tools from
that checkout while in caller scratch:

```sh
"$python_bin" -I -m pip install --require-hashes -r "$shared_tools_checkout/license-headers/requirements-reuse.txt"
"$python_bin" -I -m reuse --version
```

Verify that it reports REUSE 6.2.0 and use this interpreter throughout.

Before converting, save a byte-for-byte copy of the caller's actual `.reuse/dep5`
outside the source and scratch checkouts. Use `cmp` to verify that the backup
and the scratch checkout's `.reuse/dep5` each match the original. Keep the
backup until verification is complete. Do this even if the file is ignored or
untracked; Git may have no copy. Run `"$python_bin" -I -m reuse --root "$scratch"
lint --json` and save the original report outside the checkout. Confirm it lists
exactly the expected original covered paths and is not empty; a green result
for zero files does not validate the input.

Once the original is recoverable and the report verified, check that the output
path is absent: both `test ! -e "$scratch/REUSE.toml"` and
`test ! -L "$scratch/REUSE.toml"` must succeed. Then run
`"$python_bin" -I -m reuse --root "$scratch" convert-dep5`. This creates
`REUSE.toml` and removes `.reuse/dep5`; the two formats cannot coexist.

Compare the generated metadata with the **whole** original, including the first
(package header) paragraph, all `Files:` paragraphs, stand-alone `License:`
paragraphs, and continuation lines of `License:` fields. The converter can omit
package-level `License`, `Copyright`, and `Comment` fields and stand-alone prose,
or carry inline prose into `SPDX-License-Identifier`. That field should contain
only the original SPDX expression. Verify that the original licence, copyright,
and notice text is retained verbatim in the appropriate licence-text or notice
files (for example `LICENSES/<LicenseRef-…>.txt` for a custom licence). Stop if
you cannot account for the original text without changing it or the expression.

Run the same `--root "$scratch" lint --json` command after corrections and save
its output outside the checkout. Compare by `files[].path`: every original path
must still have the same sets of `spdx_expressions[].value` (full expressions,
including `AND` and `OR`) and `copyrights[].value`. Ignore order and the `source`
and `source_type`
labels, which can change with the format. Review every added path separately
(for example an annotated `NOTICE` added to preserve original text): verify its
intended content and resolved metadata and allow only those expected additions.
Review the generated rules, since a DEP5 glob can match different files once
converted even if file headers or `.license` sidecars keep lint green. Keep
stderr visible: existing findings may give a complete report with exit 1, but
read errors, failed parses, or incomplete reports block comparison.

Stage only the reviewed migration and inspect `git diff --cached`. Verify the
exact staged tree in a fresh Git snapshot, not the working tree or `HEAD`.
For example, from the staging checkout root, set `snapshot` to the absolute
path of a new empty directory outside the working tree and run:

```sh
staged_tree=$(git write-tree) &&
git clone --shared --no-checkout . "$snapshot" &&
git -C "$snapshot" read-tree "$staged_tree" &&
git -C "$snapshot" checkout-index --all &&
test "$(git -C "$snapshot" write-tree)" = "$staged_tree" &&
git -C "$snapshot" diff --exit-code
```

Before committing, use `"$python_bin" -I -m reuse --root "$snapshot" lint --json`
for the report comparison. Repeat the whole-source review against the saved DEP5
bytes. Compare every approved licence-text and notice file, including each
expected addition, against its raw blob in the staged tree. Neither per-file
lint nor checkout bytes prove the match: Git attributes can change line endings
on checkout. For each repository-relative `path`, set `reviewed_text` to the
approved copy and `blob_copy` to a new temporary file path outside the checkouts:

```sh
git -C "$snapshot" cat-file blob "$staged_tree:$path" >"$blob_copy" &&
cmp "$reviewed_text" "$blob_copy"
```

Stop if blob extraction or comparison fails.

Run the gates from an empty directory outside the caller, scratch, snapshot,
and tools checkouts, not from the caller tree. Use `python_bin` and the absolute
paths to `gate_mode.py` and its tools in the pinned `shared_tools_checkout`.
Pass `--root "$snapshot"` explicitly to `check_reuse_lint.py` and, if enabled,
`check_headers.py`. Use the caller's mode and configured options, including any
baseline comparison. Do not accept an unrun or indeterminate check, or treat
report-mode findings as a clean verdict.
Recheck the caller base commit and `git write-tree` before committing; if either
has changed, verify the new snapshot. The migration does not fix unrelated
findings.
