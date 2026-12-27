# SetupDoctor v0.2.0

A local checkout preflight that answers: **what should I check before trying to start this project on a fresh machine?**

No telemetry, no network requests, no dependencies beyond Python 3.11+, no execution of scanned project code.

## Run it

From this folder:

```sh
python -m setupdoctor examples/broken-app
python -m setupdoctor examples/broken-app --json
python -m setupdoctor examples/monorepo --workspace
python -m setupdoctor examples/monorepo --workspace --json
python -m unittest discover -s tests -v
```

For another checkout, substitute its path. Optional local installation: `python -m pip install .`, then use `setupdoctor PATH`.

### New in v0.2: workspace mode

`--workspace` discovers manifest directories up to four levels below the selected root, with at most 1,000 directories and 40 nested projects. Each project gets a separate evidence report; a parent scan skips discovered nested project source to avoid duplicate findings. The exit code covers all discovered projects.

For npm/Yarn/Bun-style `package.json` workspace declarations, simple single-segment globs such as `apps/*` or exact paths are recognized; if one root lockfile exists, matching members report it as inherited rather than missing. An explicit different member package manager is an error. Relative requirements include paths may point to another file within the workspace. `pnpm-workspace.yaml` is detected, but advanced YAML, recursive globs, negation and custom layouts are not interpreted; scan those app roots directly or inspect membership manually. Root `.env` values are never assumed inherited by children.

Exit 0 means no detected errors; warnings may still exist. Exit 1 means a concrete detected blocker exists, such as an invalid manifest, incompatible supported Python version, missing tool, conflicting package manager, or missing requirements include. Exit 2 indicates CLI argument errors.

## What it checks

- JSON/TOML root manifests; Python and Node runtime availability on PATH, with Python's simple numeric requires-python comparisons.
- Node package manager declaration against npm/pnpm/yarn/bun lockfile format; Python lockfiles and Docker availability.
- Root requirements includes and standard development entry-point declarations.
- Local .env **names only**, example names, inherited environment names, and static source references. It does not print secret values or include raw source snippets.
- A local terminal or JSON report with evidence locations, remediation ideas and explicit unknowns.

## Safety and limitations

Nothing in the inspected repository is executed. The scanner has no default subprocess calls, no package installs, no automatic edits, no network and no secret value validation. PATH checks only confirm discoverability, not executable authenticity. Node pin checking is manual; Python uses SetupDoctor's own interpreter and evaluates a conservative numeric subset of PEP 440. It does not install or validate dependency resolution, run service health checks, interpret complex shell commands or guarantee setup success.

The default mode inspects top-level Node/Python manifests; workspace mode does the same for each discovered project. Each project scans no more than 400 source files of at most 512 KiB each. Symlinked files/directories and typical dependency/cache directories are skipped. Dynamic environment access, framework-specific env loading, comments and optional variables can cause incomplete or conservative warnings. Missing example variables are warnings, not proven runtime blockers. Use direct single-app mode when a workspace layout is outside the discovery bounds.

Both synthetic example projects are intentionally broken; exit 1 is expected. Use the documented --json option to generate a report; local tool availability may produce different counts.

## License

MIT.
