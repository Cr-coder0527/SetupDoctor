# Changelog

## 0.3.0
- Diagnose nested local pip requirement and constraint files with missing-path and cycle findings, bounded traversal, and source file/line evidence.
- Add six regression tests covering nesting, cycles, shared dependencies, scan limits, workspace paths and skipped external/symlink targets.

## 0.2.0
- Add opt-in bounded discovery of nested Python and Node applications.
- Report each project's findings and an aggregate summary.
- Avoid double-counting nested source references.
- Recognize supported simple Node workspace declarations and shared root lockfiles; flag package manager mismatches.
- Permit requirements includes within the selected workspace.
- Add a synthetic mixed-stack monorepo, example report and four workspace regressions.

## 0.1.0
- Initial read-only manifest, runtime presence, dependency manager, entry-point and environment-name checks.
