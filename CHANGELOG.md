# Changelog — CDT_Engineer

## [0.2.2] — 2026-12-10

- TDQS P4: add a `tool_filter` discovery affordance to `help` and `system_capabilities` (case-insensitive substring filter; `help` also returns the `tools` catalog of all 19 public tool names). No new tool; `public_tool_count` and `contract_hash` still describe the full contract.
- TDQS: add `Side-effects:` and `Disambiguation:` statements to all 19 tool descriptions; extend the boundary test to assert `readOnlyHint` for all 19 tools.
- Docs: correct the provider version in the lifecycle contract (`0.2.0` → `0.2.1`); clarify that the execution-environment and standards-governance headers carry per-document versions; state the gateway de-registration (live off 2026-12-10) and that `main` was unreleased past tag `v.0.2.1` at the time (closed by this release).
- Correction (2026-12-10): the provider has no Glama page or grade; the "Glama TDQS Grade A" wording in the 0.2.1 entry below was inaccurate. The parameter half is verified (64/64 parameters carry detailed typed Field descriptions).

- Release 0.2.2: version bumped in `pyproject.toml`, `__version__`, README, the lifecycle contract and release docs. The managed `.227` service still runs the `v.0.2.1` build; deployment is separate from this source release.

## [0.2.1] — 2026-10-23

- Add OSI-approved MIT License and update repository package metadata.
- Annotate all 19 tool parameters with detailed typed Field descriptions for Glama TDQS Grade A.
- Add ready-to-install MCP client quickstart configurations (Claude Desktop & Cursor) in README.

## [0.2.0] — 2026-10-18

- Feat: Dual Technical & Visual Quality Gate Policy (`docs/DUAL_QUALITY_GATE_POLICY.md`) and deterministic evaluation helper (`execution/dual_quality_gate.py`). Both gates must independently pass on the identical final artifact SHA-256 before release.
- Feat: Observable Incremental Construction verification (`execution/incremental_construction.py`) to prevent one-shot generation and fake reveals in interactive CAD/DCC workflows.
- Integration: Integrated dual quality gate and incremental construction assessments into `execution/stage_runner.py` (via `run_profile`), `execution/release_bundle.py` (via `assess_release_bundle`), and `cdt_engineer/server.py` (via `profile_assess`).
- Refactor: Generic abstraction for artifact revisions (`native_artifact_sha256`) in incremental construction, preserving fallback compatibility for `native_skp_sha256`.
- Contract hygiene: Streamlined public software operating guide boundaries (`software/sketchup/OPERATING_GUIDE.md`) to keep demo/research script execution strictly separated from public MCP provider standards.

## [0.1.1] — 2026-10-10

- Documentation maintenance: current stable package 0.1.1 (tag `v.0.1.1`), user-facing installation/release guide and credential-safe rollback instructions.
- API contract remains `cdt-engineer-v1-alpha7`. No native feature or tool registration was changed by this release.
- Source release publication is separate from installed provider state and workstation-native verification.

## [0.1.0] — 2026-10-10

- Initial stable CDT product version under the `v.0.x.x` tag policy. Older benchmark, upstream and R&D evidence retains its original source identity.
