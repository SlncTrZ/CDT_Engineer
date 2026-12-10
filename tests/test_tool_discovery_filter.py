# TDQS P4 tool discovery: tool_filter on help and system_capabilities.
# Mirrors the SketchUp tool_filter pattern (case-insensitive substring).
from __future__ import annotations

import pytest
from fastmcp import Client

from cdt_engineer.config import Settings
from cdt_engineer.contract_identity import PUBLIC_TOOL_COUNT
from cdt_engineer.server import _TOOL_DESCRIPTIONS, create_mcp

ALL_TOOLS = sorted(_TOOL_DESCRIPTIONS)


def _schema(tool):
    return getattr(tool, "inputSchema", None) or getattr(tool, "parameters", {}) or {}


@pytest.mark.asyncio
async def test_help_returns_full_tool_catalog_without_filter():
    app = create_mcp(Settings(auth_token=""))
    async with Client(app) as client:
        result = await client.call_tool("help", {})
    payload = result.structured_content or {}
    assert payload["tools"] == ALL_TOOLS
    assert len(payload["tools"]) == PUBLIC_TOOL_COUNT == 19
    assert len(payload["capabilities"]) == 16
    assert payload["public_tool_count"] == 19


@pytest.mark.asyncio
async def test_help_tool_filter_narrows_tools_and_capabilities():
    app = create_mcp(Settings(auth_token=""))
    async with Client(app) as client:
        full = await client.call_tool("help", {})
        filtered = await client.call_tool("help", {"tool_filter": "qa"})
        upper = await client.call_tool("help", {"tool_filter": "QA"})
        none = await client.call_tool("help", {"tool_filter": "zzz-no-such-tool"})
    assert not filtered.is_error
    tools = filtered.structured_content["tools"]
    assert tools == ["qa_check"]
    assert upper.structured_content["tools"] == tools  # case-insensitive
    assert none.structured_content["tools"] == []
    caps = filtered.structured_content["capabilities"]
    assert list(caps) == ["engineering.qa_check"]
    # The full contract is unchanged by filtering.
    assert filtered.structured_content["public_tool_count"] == 19
    assert filtered.structured_content["contract_hash"] == full.structured_content["contract_hash"]
    assert len(filtered.structured_content["contract_hash"]) == 64


@pytest.mark.asyncio
async def test_system_capabilities_tool_filter_narrows_rows():
    app = create_mcp(Settings(auth_token=""))
    async with Client(app) as client:
        full = await client.call_tool("system_capabilities", {})
        filtered = await client.call_tool("system_capabilities", {"tool_filter": "release"})
        none = await client.call_tool("system_capabilities", {"tool_filter": "zzz-no-such-tool"})
    assert not filtered.is_error
    rows = filtered.structured_content["capabilities"]
    assert 0 < len(rows) < len(full.structured_content["capabilities"])
    assert all("release" in key for key in rows)
    assert "engineering.release_bundle_check" in rows
    assert none.structured_content["capabilities"] == {}
    # public_tool_count still describes the full contract.
    assert filtered.structured_content["public_tool_count"] == PUBLIC_TOOL_COUNT == 19


@pytest.mark.asyncio
async def test_tool_filter_is_visible_in_served_schema_and_surface_unchanged():
    app = create_mcp(Settings(auth_token=""))
    async with Client(app) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    assert len(tools) == PUBLIC_TOOL_COUNT == 19
    assert set(tools) == set(_TOOL_DESCRIPTIONS)
    for name in ("help", "system_capabilities"):
        schema = _schema(tools[name])
        assert "tool_filter" in schema.get("properties", {}), name
        assert tools[name].annotations.readOnlyHint is True, name
