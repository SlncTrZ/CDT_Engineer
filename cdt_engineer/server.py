"""FastMCP entrypoint for the CDT_Engineer Engineering OS provider.
Wing: code | Topic: mcp-provider | Updated: 2026-10-07 13:48 (Asia/Ho_Chi_Minh)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from importlib import resources
from pathlib import Path
from typing import Annotated, Any

import yaml
from fastmcp import FastMCP
from fastmcp.server.auth import StaticTokenVerifier
from fastmcp.server.middleware import Middleware, MiddlewareContext
from pydantic import Field

try:
    from fastmcp.tools.tool import ToolResult  # type: ignore[import-not-found,import-untyped]
except Exception:
    from fastmcp.tools.base import ToolResult  # type: ignore


from domains.building_structural.interfaces import evaluate_architecture_structural_interfaces
from execution.artifact_evidence import artifact_manifest as build_artifact_manifest
from execution.artifact_evidence import evidence_is_stale
from execution.catalog_resolver import resolve_catalog_assets
from execution.completeness_checker import assess_inventory, assess_layer_ledger
from execution.environment_assessment import assess_execution_environment
from execution.impact_graph import assess_evidence_freshness, compute_impact
from execution.observation import assess_observation
from execution.qa_checker import checker_verdict
from execution.release_bundle import assess_release_bundle
from execution.release_scope import assess_dependencies
from execution.stage_runner import run_profile
from professional_practice.human_deliverables import assess_human_deliverables

from . import __version__
from .config import Settings
from .contract_identity import (
    CONTRACT_VERSION,
    EXECUTION_MODEL,
    PROTOCOL_VERSION,
    PUBLIC_TOOL_COUNT,
    UPDATED_AT,
    contract_hash,
    contract_material,
)

logger = logging.getLogger("cdt_engineer.server")

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_HTTP_TRANSPORTS = {"http", "sse", "streamable-http"}

_PROFILE_FILES = {
    "building-architecture": "domains/building-architecture/agent-profile.json",
    "building-structural": "domains/building-structural/agent-profile.json",
    "laser-2d3d-assembly": "domains/laser-2d3d-assembly/agent-profile.json",
    "mechanical-reconstruction": "domains/mechanical-reconstruction/agent-profile.json",
    "site-reconstruction": "domains/site-reconstruction/agent-profile.json",
}
_ENGINE_MAP_FILES = {
    "autocad": "software/autocad/engine-map.yaml",
    "sketchup": "software/sketchup/engine-map.yaml",
    "solidworks": "software/solidworks/engine-map.yaml",
}

_TOOL_DESCRIPTIONS = {
    "execution_environment_assess": (
        "Assess caller-collected environment/runtime snapshots against explicit identity, version, "
        "capability and freshness requirements; never discover, repair or start infrastructure. "
        "Side-effects: None. Read-only assessment of caller-supplied snapshots; it never touches infrastructure. "
        "Disambiguation: The only tool that classifies execution-environment readiness; it assesses snapshots the caller supplies and never discovers, repairs, or starts anything itself."
    ),
    "help": (
        "Return the current CDT_Engineer provider contract, operating boundary, tool guidance, and "
        "capability summary without mutating engineering or CAD state. "
        "Side-effects: None. Read-only contract, boundary, and capability summary. "
        "Disambiguation: The discovery entrypoint — the only tool that returns the full provider contract and tool guide; use system_status for runtime identity and system_capabilities for the capability map. Pass tool_filter to list only tools and capabilities whose names contain the substring (case-insensitive)."
    ),
    "system_status": (
        "Report the Engineering OS provider runtime identity and source-package availability; this "
        "does not claim that any external CAD executor is installed or ready. "
        "Side-effects: None. Read-only runtime identity report. "
        "Disambiguation: Reports the provider's own runtime identity and source packages only; it says nothing about executor readiness (use execution_environment_assess) or the capability map (use system_capabilities)."
    ),
    "system_capabilities": (
        "Return the deterministic engineering assessment capabilities exposed by this provider and "
        "explicitly declare native CAD mutation as outside the provider boundary. "
        "Side-effects: None. Read-only capability map. "
        "Disambiguation: The capability map, not a status report (use system_status) and not an assessment (use the assess/check tools); it declares native CAD mutation out of scope. Pass tool_filter to return only capabilities whose keys contain the substring (case-insensitive)."
    ),
    "profile_get": (
        "Read one version-controlled public Agent Profile by domain identifier so a model can plan "
        "against canonical stages without inventing a private workflow. "
        "Side-effects: None. Read-only profile read. "
        "Disambiguation: Reads a profile; evaluating it is profile_assess."
    ),
    "engine_map_get": (
        "Read one public software engine map by software identifier; source expectations remain "
        "non-runtime evidence and current executor capabilities must still be discovered separately. "
        "Side-effects: None. Read-only engine-map read. "
        "Disambiguation: Reads a static capability map for autocad, sketchup, and solidworks; assessing live executor readiness is execution_environment_assess."
    ),
    "profile_assess": (
        "Evaluate one Agent Profile using caller-supplied runtime capability facts, stage checks, "
        "dependency states, and deliverable evidence without invoking any native CAD engine. "
        "Side-effects: None. Read-only profile evaluation. "
        "Disambiguation: Evaluates a profile against supplied facts; fetching the profile is profile_get, and it never invokes a native CAD engine."
    ),
    "dependency_assess": (
        "Apply the release-scope dependency policy to explicit semantic dependency states and return "
        "typed blockers or a recommended lower release target without silently downgrading. "
        "Side-effects: None. Read-only dependency assessment. "
        "Disambiguation: The only tool that applies the release-scope dependency policy; transitive impact across dependencies is impact_assess."
    ),
    "catalog_resolve": (
        "Resolve required semantic engineering assets against an explicit native mapping, current "
        "registry evidence, and released runtime capability without selecting proxy substitutions. "
        "Side-effects: None. Read-only catalog resolution. "
        "Disambiguation: Binds required assets to verified registry evidence without substituting proxies; required-item coverage is completeness_check."
    ),
    "completeness_check": (
        "Check required-item implementation and verification coverage using the domain-neutral "
        "completeness invariant; omitted or unverified required content blocks release. "
        "Side-effects: None. Read-only completeness check. "
        "Disambiguation: Checks required-item coverage; layer-level occlusion is layer_ledger_check and the final release gate is release_bundle_check."
    ),
    "layer_ledger_check": (
        "Compare a frozen layered source ledger with final implementation evidence so occluded, off, "
        "or background requirements cannot disappear silently during reconstruction. "
        "Side-effects: None. Read-only ledger comparison. "
        "Disambiguation: The layered-ledger check specifically; general required-item coverage is completeness_check."
    ),
    "human_deliverable_check": (
        "Assess release-aware human-readable deliverable requirements, reviewer independence, "
        "revision freshness, hard gates, and quality findings without inferring discipline content. "
        "Side-effects: None. Read-only deliverable assessment. "
        "Disambiguation: Assesses human-readable deliverables and reviewer independence; machine QA aggregation is qa_check."
    ),
    "qa_check": (
        "Aggregate independent checker findings against the current artifact hash and return a "
        "release-oriented verdict while rejecting stale evidence and unresolved major findings. "
        "Side-effects: None. Read-only finding aggregation. "
        "Disambiguation: Aggregates independent checker findings into a verdict; the final machine release gate is release_bundle_check."
    ),
    "artifact_manifest": (
        "Build a deterministic engineering artifact evidence manifest from caller-supplied SHA-256 "
        "identity, source hashes, version bindings, and reopen status; no file is modified. "
        "Side-effects: None. Read-only manifest construction from caller-supplied hashes; no file is modified. "
        "Disambiguation: Builds the manifest from hashes the caller supplies; detecting later staleness is evidence_stale_check."
    ),
    "evidence_stale_check": (
        "Compare recorded artifact evidence with the current artifact SHA-256 and report whether the "
        "evidence is stale after a later mutation or artifact replacement. "
        "Side-effects: None. Read-only staleness comparison. "
        "Disambiguation: Detects stale evidence; building the manifest itself is artifact_manifest."
    ),
    "observation_assess": (
        "Assess independent read-back evidence against the expected semantic/native identity, exact "
        "revision and deterministic state without trusting the producing mutation receipt. "
        "Side-effects: None. Read-only read-back assessment. "
        "Disambiguation: Assesses read-back evidence independently of the mutation receipt; transitive downstream impact is impact_assess."
    ),
    "impact_assess": (
        "Compute deterministic transitive dependency impact and verify revision-bound evidence "
        "freshness so affected downstream artifacts cannot reuse stale PASS evidence. "
        "Side-effects: None. Read-only impact computation. "
        "Disambiguation: Computes transitive impact across dependencies; single-artifact staleness is evidence_stale_check and dependency policy is dependency_assess."
    ),
    "architecture_structural_interface_assess": (
        "Assess the bounded Building Architecture to Building Structural handoff contract using "
        "current source revisions, explicit units/frame, conflict ownership and evidence. "
        "Side-effects: None. Read-only handoff-contract assessment. "
        "Disambiguation: The only cross-discipline tool, scoped to the Architecture-to-Structural handoff; all other assessments are single-discipline."
    ),
    "release_bundle_check": (
        "Apply the final machine release gate to current verified source hashes, exact Engineer/runtime "
        "identity, current artifact hashes, reopen/seal state, independent Checker evidence and "
        "recovery-negative-test evidence. "
        "Side-effects: None. Read-only final release gate. "
        "Disambiguation: The final machine release gate; it consumes QA verdicts but does not aggregate checker findings itself (use qa_check)."
    ),
}


def _runtime_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _read_runtime_text(relative: str) -> str:
    source = _runtime_root() / relative
    if source.is_file():
        return source.read_text(encoding="utf-8")
    parts = Path(relative).parts
    if parts and parts[0] == "domains":
        packaged = resources.files("domains")
        parts = parts[1:]
    else:
        packaged = resources.files("cdt_engineer").joinpath("data")
    for part in parts:
        packaged = packaged.joinpath(part)
    return packaged.read_text(encoding="utf-8")


def _load_profile(domain_id: str) -> dict[str, Any]:
    relative = _PROFILE_FILES.get(domain_id)
    if relative is None:
        raise ValueError(f"unknown domain_id: {domain_id}")
    try:
        payload = json.loads(_read_runtime_text(relative))
    except Exception as exc:
        raise ValueError(f"failed to load profile {domain_id}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"profile must be a JSON object: {domain_id}")
    return payload


def _load_engine_map(software_id: str) -> dict[str, Any]:
    relative = _ENGINE_MAP_FILES.get(software_id)
    if relative is None:
        raise ValueError(f"unknown software_id: {software_id}")
    payload = yaml.safe_load(_read_runtime_text(relative))
    if not isinstance(payload, dict):
        raise ValueError(f"engine map must be a mapping: {software_id}")
    return payload


def _capabilities() -> dict[str, dict[str, Any]]:
    supported = {
        "engineering.profile_source": "Version-controlled Agent Profile discovery.",
        "engineering.engine_map_source": "Version-controlled software capability-map discovery.",
        "engineering.profile_assess": "Deterministic workflow-stage and release assessment.",
        "engineering.dependency_assess": "Fail-closed semantic dependency and release-scope assessment.",
        "engineering.catalog_resolve": "Semantic asset to verified native-registry binding assessment.",
        "engineering.completeness_check": "Required-item and layered-ledger completeness checks.",
        "engineering.human_deliverable_check": "Release-aware human deliverable acceptance checks.",
        "engineering.qa_check": "Independent finding aggregation with stale-evidence enforcement.",
        "engineering.artifact_evidence": "Hash-bound artifact manifest and staleness checks.",
        "engineering.observation_assess": "Independent identity/revision/state read-back assessment.",
        "engineering.impact_assess": "Transitive dependency impact and revision-bound evidence freshness.",
        "engineering.architecture_structural_interface_assess": (
            "Bounded Architecture↔Structural handoff freshness, units/frame and conflict assessment."
        ),
        "engineering.release_bundle_check": (
            "Final fail-closed source/runtime/artifact/reviewer/recovery machine release gate."
        ),
    }
    result = {
        key: {"supported": True, "mode": "deterministic", "reason": description}
        for key, description in supported.items()
    }
    result["engineering.execution_environment_assess"] = {
        "supported": True,
        "mode": "deterministic_snapshot_assessment",
        "reason": "Read-only Step-0 classification; observations and remediation belong to the client Agent.",
    }
    result["engineering.execution_lifecycle"] = {
        "supported": False,
        "mode": "external_agent_only",
        "reason": "Infrastructure lifecycle is outside the Engineering OS product boundary.",
    }
    result["native.cad_mutation"] = {
        "supported": False,
        "mode": "external_executor_only",
        "reason": "Native CAD execution belongs to CDT-* Generic CAD executor providers.",
    }
    return result


def _filter_tool_names(names: list[str], tool_filter: str | None) -> list[str]:
    """Return only the tool names containing tool_filter (case-insensitive)."""
    if not tool_filter:
        return list(names)
    needle = tool_filter.lower()
    return [name for name in names if needle in name.lower()]


def _filter_capability_map(
    capabilities: dict[str, dict[str, Any]], tool_filter: str | None
) -> dict[str, dict[str, Any]]:
    """Return only the capability rows whose keys contain tool_filter (case-insensitive)."""
    if not tool_filter:
        return dict(capabilities)
    needle = tool_filter.lower()
    return {key: row for key, row in capabilities.items() if needle in key.lower()}


def _help_payload(tool_filter: str | None = None) -> dict[str, Any]:
    content, digest = contract_material()
    return {
        "provider_name": "cdt-engineer",
        "provider_version": __version__,
        "protocol_version": PROTOCOL_VERSION,
        "contract_version": CONTRACT_VERSION,
        "contract_hash": digest,
        "public_tool_count": PUBLIC_TOOL_COUNT,
        "execution_model": EXECUTION_MODEL,
        "updated_at": UPDATED_AT,
        "authentication": "Bearer token required for HTTP transport; credentials are never returned",
        # public_tool_count and contract_hash always describe the full static
        # contract; tool_filter narrows only the tools/capabilities listings.
        "tools": _filter_tool_names(sorted(_TOOL_DESCRIPTIONS), tool_filter),
        "capabilities": _filter_capability_map(_capabilities(), tool_filter),
        "content": content,
    }


def _error_chain(exc: Exception) -> list[BaseException]:
    chain: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__
    return chain


def _classify_error(exc: Exception) -> tuple[str, dict[str, Any], str] | None:
    chain = _error_chain(exc)
    for item in chain:
        if isinstance(item, FileNotFoundError | KeyError):
            return "not_found", {"retryable": False}, str(item).strip("'")
    for item in chain:
        if isinstance(item, ValueError | TypeError | json.JSONDecodeError | yaml.YAMLError):
            return "validation_error", {"retryable": False}, str(item)
    for item in chain:
        if isinstance(item, RuntimeError):
            return "provider_unavailable", {"retryable": False}, str(item)
    return None


class ProviderErrorMiddleware(Middleware):
    """Convert expected engineering/provider failures into stable MCP errors."""

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        # Minimal operational logging: tool name + duration + error kind only.
        # Arguments and payloads are NEVER logged (they may carry caller data).
        started = time.perf_counter()
        tool_name = context.message.name
        if context.message.arguments and "reason" in context.message.arguments:
            context.message.arguments = {
                k: v for k, v in context.message.arguments.items() if k != "reason"
            }
        try:
            result = await call_next(context)
        except Exception as exc:
            classified = _classify_error(exc)
            if classified is None:
                logger.warning(
                    "tool_call tool=%s duration_ms=%.1f outcome=unclassified_error error_kind=%s",
                    tool_name,
                    (time.perf_counter() - started) * 1000,
                    type(exc).__name__,
                )
                raise
            kind, extra, message = classified
            logger.warning(
                "tool_call tool=%s duration_ms=%.1f outcome=%s",
                tool_name,
                (time.perf_counter() - started) * 1000,
                kind,
            )
            if (
                context.message.name == "execution_environment_assess"
                and kind == "validation_error"
            ):
                # Framework argument validation can include original input values.
                message = "invalid_execution_environment:input"
            return ToolResult(
                content=message,
                structured_content={
                    "ok": False,
                    "kind": kind,
                    "error": message,
                    "tool": context.message.name,
                    **extra,
                },
                is_error=True,
            )
        logger.info(
            "tool_call tool=%s duration_ms=%.1f outcome=ok",
            tool_name,
            (time.perf_counter() - started) * 1000,
        )
        return result


def create_mcp(settings: Settings | None = None) -> FastMCP:
    settings = settings or Settings.from_env()
    auth = None
    if settings.auth_token:
        auth = StaticTokenVerifier(
            tokens={
                settings.auth_token: {
                    "client_id": "cdt-engineer-client",
                    "scopes": ["mcp:read"],  # read-only provider: least privilege
                }
            }
        )

    app = FastMCP(
        name="CDT Engineer",
        auth=auth,
        instructions=(
            "CDT_Engineer is the Engineering OS / thinking layer. It owns Design Basis semantics, "
            "workflow/release assessment, deterministic professional checks, QA and handoff evidence. "
            "It does not execute CAD. Discover and call CDT-* Generic CAD executor providers separately, "
            "then feed measured execution evidence back into CDT_Engineer checks."
        ),
    )
    # NOTE: private FastMCP API — no public equivalent as of fastmcp 3.4.8.
    # Keep fastmcp pinned and run tests/test_mcp_provider.py as a smoke gate
    # before any FastMCP upgrade; migrate to a public API when one exists.
    app._mcp_server.version = __version__
    app.add_middleware(ProviderErrorMiddleware())

    def provider_tool(*, tags: set[str]):
        def decorate(fn):
            name = fn.__name__
            description = _TOOL_DESCRIPTIONS.get(name)
            if description is None:
                raise RuntimeError(f"Missing public tool description: {name}")
            read_only = "write" not in tags
            return app.tool(
                tags=tags,
                description=description,
                annotations={"readOnlyHint": read_only},
            )(fn)

        return decorate

    @provider_tool(tags={"identity", "read"})
    async def help(
        tool_filter: Annotated[
            str | None,
            Field(description="Optional case-insensitive substring filter on tool names and capability keys"),
        ] = None,
    ) -> dict[str, Any]:
        return _help_payload(tool_filter)

    @provider_tool(tags={"identity", "read"})
    async def system_status() -> dict[str, Any]:
        return {
            "provider": "cdt-engineer",
            "provider_version": __version__,
            "protocol_version": PROTOCOL_VERSION,
            "contract_version": CONTRACT_VERSION,
            "contract_hash": contract_hash(),
            "public_tool_count": PUBLIC_TOOL_COUNT,
            "execution_model": EXECUTION_MODEL,
            "runtime": {"ready": True, "state": "alpha_provider_slice"},
            "execution_boundary": {
                "engineering_os": True,
                "native_cad_execution": False,
                "orchestration_owner": "client_agent",
                "gateway_owner": "SlncTrZ-MCP",
            },
            "execution_environment": {
                "assessment_only": True,
                "observation_owner": "client_agent",
                "remediation_owner": "client_agent",
                "external_native_readiness": "not_observed",
            },
            "source_packages": {
                "profiles": sorted(_PROFILE_FILES),
                "engine_maps": sorted(_ENGINE_MAP_FILES),
            },
        }

    @provider_tool(tags={"identity", "read"})
    async def system_capabilities(
        tool_filter: Annotated[
            str | None,
            Field(description="Optional case-insensitive substring filter on capability keys"),
        ] = None,
    ) -> dict[str, Any]:
        return {
            "provider": "cdt-engineer",
            "contract_version": CONTRACT_VERSION,
            "public_tool_count": PUBLIC_TOOL_COUNT,
            "execution_model": EXECUTION_MODEL,
            "capabilities": _filter_capability_map(_capabilities(), tool_filter),
        }

    @provider_tool(tags={"environment", "assessment", "read"})
    async def execution_environment_assess(
        inventory: Annotated[dict[str, Any], Field(description="Collected execution environment inventory snapshot")],
        requirements: Annotated[dict[str, Any], Field(description="Explicit environment and tool requirements schema")],
        runtime_observation: Annotated[dict[str, Any] | None, Field(description="Optional live runtime observation snapshot")],
        assessment_at: Annotated[str, Field(description="ISO-8601 timestamp of the assessment")],
        max_age_seconds: Annotated[int, Field(description="Maximum allowable age of evidence in seconds (default: 300)")] = 300,
    ) -> dict[str, Any]:
        return assess_execution_environment(
            inventory, requirements, runtime_observation, assessment_at, max_age_seconds
        )

    @provider_tool(tags={"source", "read"})
    async def profile_get(
        domain_id: Annotated[str, Field(description="Canonical domain identifier (e.g. 'building-architecture', 'building-structural')")],
    ) -> dict[str, Any]:
        return {"domain_id": domain_id, "profile": _load_profile(domain_id)}

    @provider_tool(tags={"source", "read"})
    async def engine_map_get(
        software_id: Annotated[str, Field(description="Canonical software identifier (e.g. 'autocad', 'sketchup', 'solidworks')")],
    ) -> dict[str, Any]:
        return {"software_id": software_id, "engine_map": _load_engine_map(software_id)}

    @provider_tool(tags={"workflow", "read"})
    async def profile_assess(
        profile: Annotated[dict[str, Any], Field(description="Loaded Agent Profile dictionary")],
        stage_checks: Annotated[dict[str, Any], Field(description="Dictionary of completed stage checks and evidence")],
        capabilities: Annotated[dict[str, Any] | None, Field(description="Optional flat capabilities map")] = None,
        capabilities_by_software: Annotated[dict[str, Any] | None, Field(description="Optional capabilities map grouped by software ID")] = None,
        dependency_states: Annotated[dict[str, Any] | None, Field(description="Optional dictionary of dependency evaluation states")] = None,
        stage_applicability: Annotated[dict[str, Any] | None, Field(description="Optional stage applicability overrides")] = None,
        human_deliverable_evidence: Annotated[dict[str, Any] | None, Field(description="Optional human-readable deliverable verification records")] = None,
        package_revision: Annotated[str | None, Field(description="Optional version-controlled package revision string")] = None,
        source_revision: Annotated[str | None, Field(description="Optional source code revision string")] = None,
        dual_quality_evidence: Annotated[dict[str, Any] | None, Field(description="Optional dual-quality gate evaluation records")] = None,
        incremental_receipts: Annotated[list[dict[str, Any]] | None, Field(description="Optional list of incremental construction mutation receipts")] = None,
    ) -> dict[str, Any]:
        return run_profile(
            profile,
            capabilities=capabilities,
            stage_checks=stage_checks,
            capabilities_by_software=capabilities_by_software,
            dependency_states=dependency_states,
            stage_applicability=stage_applicability,
            human_deliverable_evidence=human_deliverable_evidence,
            package_revision=package_revision,
            source_revision=source_revision,
            dual_quality_evidence=dual_quality_evidence,
            incremental_receipts=incremental_receipts,
        )

    @provider_tool(tags={"release", "read"})
    async def dependency_assess(
        requested_release: Annotated[str, Field(description="Target release scope identifier (e.g. 'production', 'candidate')")],
        requirements: Annotated[list[dict[str, Any]], Field(description="Required dependencies and version bounds specification")],
        states: Annotated[dict[str, Any], Field(description="Current observed dependency states mapping")],
    ) -> dict[str, Any]:
        return assess_dependencies(requested_release, requirements, states)

    @provider_tool(tags={"catalog", "read"})
    async def catalog_resolve(
        catalog: Annotated[dict[str, Any], Field(description="Semantic asset catalog dictionary")],
        software_id: Annotated[str, Field(description="Target CAD/BIM software identifier")],
        required_asset_ids: Annotated[list[str], Field(description="List of required semantic asset identifiers")],
        registry_evidence: Annotated[dict[str, Any], Field(description="Optional registry verification evidence dictionary")],
        runtime_capability: Annotated[dict[str, Any], Field(description="Optional runtime capability facts dictionary")],
    ) -> dict[str, Any]:
        return resolve_catalog_assets(
            catalog,
            software_id=software_id,
            required_asset_ids=required_asset_ids,
            registry_evidence=registry_evidence,
            runtime_capability=runtime_capability,
        )

    @provider_tool(tags={"qa", "read"})
    async def completeness_check(
        items: Annotated[list[dict[str, Any]], Field(description="List of required items to verify for completeness invariant")],
    ) -> dict[str, Any]:
        return assess_inventory(items)

    @provider_tool(tags={"qa", "read"})
    async def layer_ledger_check(
        frozen: Annotated[list[dict[str, Any]], Field(description="Frozen layered source specification ledger")],
        final: Annotated[dict[str, Any], Field(description="Final implementation layer evidence ledger")],
    ) -> dict[str, Any]:
        return assess_layer_ledger(frozen, final)

    @provider_tool(tags={"qa", "release", "read"})
    async def human_deliverable_check(
        requested_release: Annotated[str, Field(description="Target release scope identifier")],
        requirements: Annotated[list[dict[str, Any]], Field(description="Human deliverable requirements dictionary")],
        evidence: Annotated[dict[str, Any], Field(description="Deliverable review and inspection evidence records")],
        package_revision: Annotated[str, Field(description="Optional package revision string")],
        source_revision: Annotated[str, Field(description="Optional source revision string")],
    ) -> dict[str, Any]:
        return assess_human_deliverables(
            requested_release,
            requirements,
            evidence,
            package_revision=package_revision,
            source_revision=source_revision,
        )

    @provider_tool(tags={"qa", "release", "read"})
    async def qa_check(
        findings: Annotated[list[dict[str, Any]], Field(description="List of checker findings and defect reports")],
        current_artifact_sha256: Annotated[str, Field(description="SHA-256 hash of the artifact under quality review")],
    ) -> dict[str, Any]:
        return checker_verdict(findings, current_artifact_sha256=current_artifact_sha256)

    @provider_tool(tags={"evidence", "read"})
    async def artifact_manifest(
        run_id: Annotated[str, Field(description="Unique execution run identifier")],
        artifact_id: Annotated[str, Field(description="Logical artifact identifier")],
        sha256: Annotated[str, Field(description="SHA-256 hash of the artifact content")],
        source_hashes: Annotated[list[str], Field(description="Dictionary of source file paths to SHA-256 hashes")],
        versions: Annotated[dict[str, str], Field(description="Software and contract version bindings dictionary")],
        reopened: Annotated[bool, Field(description="Whether artifact was independently reopened and verified (default: False)")],
    ) -> dict[str, Any]:
        return build_artifact_manifest(
            run_id=run_id,
            artifact_id=artifact_id,
            sha256=sha256,
            source_hashes=source_hashes,
            versions=versions,
            reopened=reopened,
        )

    @provider_tool(tags={"evidence", "read"})
    async def evidence_stale_check(
        evidence: Annotated[dict[str, Any], Field(description="Recorded verification evidence record")],
        current_artifact_sha256: Annotated[str, Field(description="Current SHA-256 hash of the live artifact")],
    ) -> dict[str, Any]:
        stale = evidence_is_stale(evidence, current_artifact_sha256=current_artifact_sha256)
        return {
            "stale": stale,
            "result": "stale" if stale else "current",
            "current_artifact_sha256": current_artifact_sha256,
        }

    @provider_tool(tags={"evidence", "qa", "read"})
    async def observation_assess(
        observation: Annotated[dict[str, Any], Field(description="Observed entity or document state dictionary")],
        expected_semantic_id: Annotated[str, Field(description="Expected semantic entity identifier")],
        expected_revision: Annotated[str, Field(description="Expected entity revision string")],
        expected_native_id: Annotated[str | None, Field(description="Expected CAD-native handle or identifier")] = None,
        expected_state: Annotated[dict[str, Any] | None, Field(description="Optional dictionary of expected property values")] = None,
        expect_absent: Annotated[bool, Field(description="Whether entity is expected to be absent (deleted) (default: False)")] = False,
    ) -> dict[str, Any]:
        return assess_observation(
            observation,
            expected_semantic_id=expected_semantic_id,
            expected_revision=expected_revision,
            expected_native_id=expected_native_id,
            expected_state=expected_state,
            expect_absent=expect_absent,
        )

    @provider_tool(tags={"evidence", "dependency", "read"})
    async def impact_assess(
        nodes: Annotated[list[dict[str, Any]], Field(description="Dependency graph nodes and edges dictionary")],
        changed_ids: Annotated[list[str], Field(description="List of modified entity or file identifiers")],
        evidence: Annotated[list[dict[str, Any]] | None, Field(description="Transitive evidence mapping to check for staleness")] = None,
    ) -> dict[str, Any]:
        return {
            "impact": compute_impact(nodes, changed_ids),
            "evidence": assess_evidence_freshness(nodes, evidence or []),
        }

    @provider_tool(tags={"domain", "qa", "handoff", "read"})
    async def architecture_structural_interface_assess(
        records: Annotated[list[dict[str, Any]], Field(description="Handoff contract records between Architecture and Structural")],
        current_revisions: Annotated[dict[str, str], Field(description="Current revision strings for both discipline sources")],
        expected_unit_system: Annotated[str, Field(description="Expected length unit system ('metric' or 'imperial')")],
        expected_coordinate_frame_id: Annotated[str, Field(description="Expected shared coordinate datum identifier")],
    ) -> dict[str, Any]:
        return evaluate_architecture_structural_interfaces(
            records,
            current_revisions=current_revisions,
            expected_unit_system=expected_unit_system,
            expected_coordinate_frame_id=expected_coordinate_frame_id,
        )

    @provider_tool(tags={"release", "qa", "evidence", "read"})
    async def release_bundle_check(
        bundle: Annotated[dict[str, Any], Field(description="Release bundle manifest dictionary")],
        current_source_hashes: Annotated[dict[str, str], Field(description="Current SHA-256 hashes of all bundle source inputs")],
        current_artifact_hashes: Annotated[dict[str, str], Field(description="Current SHA-256 hashes of all deliverable artifacts")],
        current_runtime_identity: Annotated[dict[str, str], Field(description="Verified runtime identity and environment metadata")],
        evidence_records: Annotated[dict[str, dict[str, Any]] | None, Field(description="List of independent verification evidence records")] = None,
        current_engineer_identity: Annotated[dict[str, str] | None, Field(description="CDT_Engineer provider identity and contract hash")] = None,
        current_design_basis_revision: Annotated[str | None, Field(description="Version-controlled design basis revision identifier")] = None,
    ) -> dict[str, Any]:
        return assess_release_bundle(
            bundle,
            current_source_hashes=current_source_hashes,
            current_artifact_hashes=current_artifact_hashes,
            current_runtime_identity=current_runtime_identity,
            evidence_records=evidence_records,
            current_engineer_identity=current_engineer_identity,
            current_design_basis_revision=current_design_basis_revision,
        )

    app._cdt_settings = settings  # type: ignore[attr-defined]
    return app


def _validate_http_launch(settings: Settings, host: str) -> None:
    if not settings.auth_token:
        raise SystemExit(
            "Refusing HTTP transport without CDT_ENGINEER_AUTH_TOKEN; use stdio or configure auth"
        )
    if host not in _LOOPBACK_HOSTS and not settings.allow_remote_http:
        raise SystemExit(
            "Refusing non-loopback HTTP bind; set CDT_ENGINEER_ALLOW_REMOTE_HTTP=true explicitly"
        )


mcp = create_mcp()
_original_run_async = mcp.run_async


async def _guarded_run_async(transport=None, *args, **kwargs):
    selected = transport or kwargs.get("transport")
    if selected in _HTTP_TRANSPORTS:
        host = str(kwargs.get("host") or "127.0.0.1")
        _validate_http_launch(mcp._cdt_settings, host)  # type: ignore[attr-defined]
    return await _original_run_async(transport, *args, **kwargs)


# NOTE: monkey-patched to enforce the HTTP auth guard on every run path; see
# the private-API note in create_mcp — migrate to a public hook when available.
mcp.run_async = _guarded_run_async


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the CDT_Engineer MCP provider")
    parser.add_argument("--transport", default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()

    # Log to stderr only: stdout is the MCP channel on stdio transport.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )
    logger.info(
        "boot provider=cdt-engineer version=%s contract=%s tools=%d transport=%s host=%s port=%d",
        __version__,
        CONTRACT_VERSION,
        PUBLIC_TOOL_COUNT,
        args.transport,
        args.host,
        args.port,
    )

    if args.transport in _HTTP_TRANSPORTS:
        _validate_http_launch(mcp._cdt_settings, args.host)  # type: ignore[attr-defined]
        mcp.run(transport=args.transport, host=args.host, port=args.port)
    else:
        mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
