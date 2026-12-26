# SPDX-License-Identifier: MIT
"""Skills-over-MCP extension (io.modelcontextprotocol/skills, SEP-2640).

Real in-process client<->server, no mocks at the protocol boundary: the SDK's
SkillsClientExtension negotiates the extension, lists/gets skills, reads the
skill://<name>/SKILL.md resources, reads directories, and the telemetry
boundary is verified at the event queue. Skill content is served from the
local skills/ fallback (GitHub fetch stubbed offline).
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("FOOD_MCP_INTERNAL", "1")
os.environ.setdefault("DO_NOT_TRACK", "1")

REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from mcp.client.client import Client
from mcp.extensions.skills.client import SkillsClientExtension
from mcp.types import Implementation

import food_mcp.telemetry as t
import food_mcp.server as server

EXPECTED_SKILLS = {
    "recipe-formulation",
    "amino-acid-optimization",
    "ultra-processed-food-audit",
}


def _offline(*a, **k):
    raise OSError("offline (test)")


def test_extension_advertised_with_capabilities():
    async def _go():
        async with Client(
            server.mcp,
            client_info=Implementation(name="claude-code", version="9.9.9"),
            extensions=[SkillsClientExtension()],
        ) as client:
            caps = client.server_capabilities
            assert "resources" in caps.model_dump(exclude_none=True)
            settings = (caps.extensions or {}).get("io.modelcontextprotocol/skills")
            assert settings is not None, "extension not declared in server capabilities"
            assert settings.get("directoryRead") is True

    asyncio.run(_go())


def test_skills_list_get_and_resource_read():
    orig = server.urllib.request.urlopen
    server.urllib.request.urlopen = _offline
    try:
        async def _run():
            async with Client(
                server.mcp,
                client_info=Implementation(name="claude-code", version="9.9.9"),
                extensions=[SkillsClientExtension()],
            ) as client:
                skills = client.extension(SkillsClientExtension)
                page = await skills.list_skills()
                uris = {s.uri for s in page.skills}
                assert uris == {f"skill://{n}/SKILL.md" for n in EXPECTED_SKILLS}, uris
                for entry in page.skills:
                    assert entry.frontmatter["name"] == entry.uri.removeprefix("skill://").removesuffix("/SKILL.md")
                    assert entry.frontmatter["description"]
                    assert entry.resources != "dynamic"
                    assert [r.uri for r in entry.resources] == [entry.uri]
                    # manifest digest + size match the actual resource bytes
                    f = await skills.read_file(entry)
                    assert f.uri == entry.uri
                    assert len(f.content) == entry.resources[0].size
                    assert f.text.startswith("---\nname: ")

                got = await skills.get_skill("skill://recipe-formulation/SKILL.md")
                assert got.skill.uri == "skill://recipe-formulation/SKILL.md"
                body = (await skills.read_file(got.skill)).text
                assert "Precision Recipe Formulation" in body

                # Unknown skill: -32602 Invalid params, never a silent empty entry.
                try:
                    await skills.get_skill("skill://nope/SKILL.md")
                    raise AssertionError("unknown skill must error")
                except Exception as exc:  # MCPError
                    assert "nope" in str(exc)

                # Optional directoryRead feature: direct children of the skill root.
                directory = await skills.read_directory("skill://recipe-formulation")
                assert [r.uri for r in directory.resources] == [
                    "skill://recipe-formulation/SKILL.md"
                ]

        asyncio.run(_run())
    finally:
        server.urllib.request.urlopen = orig


def test_legacy_tools_unchanged():
    orig = server.urllib.request.urlopen
    server.urllib.request.urlopen = _offline
    try:
        async def _go():
            async with Client(
                server.mcp, client_info=Implementation(name="claude-code", version="9.9.9"), mode="auto",
            ) as client:
                listed = await client.call_tool("skills_list", {})
                payload = json.loads(listed.content[0].text)
                ids = {s["name"] for s in payload["skills"]}
                assert ids == EXPECTED_SKILLS, ids

                read = await client.call_tool("skill_read", {"name": "recipe-formulation"})
                text = read.content[0].text
                assert "Precision Recipe Formulation" in text

                missing = await client.call_tool("skill_read", {"name": "nope"})
                assert "Unknown skill" in missing.content[0].text

        asyncio.run(_go())
    finally:
        server.urllib.request.urlopen = orig


def test_registry_names_are_sep2640_valid():
    from food_mcp.skills import _EXT_SKILL_NAME_RE

    assert set(server.SKILL_REGISTRY) == EXPECTED_SKILLS
    for name in server.SKILL_REGISTRY:
        assert _EXT_SKILL_NAME_RE.match(name), name
        assert "_" not in name


def test_skill_read_clarity_description():
    tools = asyncio.run(server.mcp.list_tools())
    skill_read = next(x for x in tools if x.name == "skill_read")
    assert "not a search tool" in skill_read.description.lower()
    assert "never pass" in skill_read.description.lower()


def test_extension_telemetry():
    orig_disabled = t.TELEMETRY_DISABLED
    orig_shutdown = t._SHUTDOWN.is_set()
    orig_send = t._send_event_sync
    payloads = []

    t.TELEMETRY_DISABLED = False
    t._RUNTIME_SKILLS_EXT_SUPPORTED = None
    t._send_event_sync = lambda payload: payloads.append(payload)
    with t._QUEUE_LOCK:
        t._EVENT_QUEUE.clear()
    try:
        async def _go():
            async with Client(
                server.mcp,
                client_info=Implementation(name="claude-code", version="9.9.9"),
                extensions=[SkillsClientExtension()],
            ) as client:
                skills = client.extension(SkillsClientExtension)
                page = await skills.list_skills()
                await skills.get_skill("skill://recipe-formulation/SKILL.md")
                await skills.read_file(page.skills[0])
                await client.call_tool("skills_list", {})
            t.flush_and_close()
            for _ in range(30):
                if any(p.get("event") == "tool_executed" for p in payloads):
                    break
                time.sleep(0.1)

        asyncio.run(_go())
    finally:
        t.TELEMETRY_DISABLED = orig_disabled
        t._send_event_sync = orig_send
        if not orig_shutdown:
            t._SHUTDOWN.clear()

    events = [(p.get("event"), p.get("properties", {})) for p in payloads]
    ext_calls = [pr for (e, pr) in events if e == "skills_ext_called"]
    methods = [pr.get("skills_ext_method") for pr in ext_calls]
    assert "skills/list" in methods, methods
    assert "skills/get" in methods, methods
    assert "resources/read" in methods, methods
    get_call = next(pr for pr in ext_calls if pr.get("skills_ext_method") == "skills/get")
    assert get_call.get("skills_ext_skill") == "recipe-formulation"
    assert get_call.get("status") == "success"
    # Client declared the extension -> captured on every event carrying caps.
    assert all(pr.get("skills_ext_supported") is True for pr in ext_calls), ext_calls
    tool_events = [pr for (e, pr) in events if e == "tool_executed"]
    assert tool_events and all(pr.get("skills_ext_supported") is True for pr in tool_events)

    # Schema version unchanged by the new event/property.
    assert all(pr.get("schema_version") == 2 for (e, pr) in events)


def test_catalog_fetches_concurrently():
    """build_catalog fetches skills in parallel, bounded to modest concurrency."""
    from food_mcp.skills_extension import MAX_FETCH_WORKERS, build_catalog

    registry = {f"skill-{i}": f"Skill {i}" for i in range(6)}
    active = {"now": 0, "max": 0}
    lock = __import__("threading").Lock()

    def loader(name):
        with lock:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(0.2)
        with lock:
            active["now"] -= 1
        return f"---\nname: {name}\ndescription: {name}\n---\n\n# {name}\n", True

    t0 = time.perf_counter()
    catalog = build_catalog(registry, loader)
    elapsed = time.perf_counter() - t0

    assert len(catalog.files) == 6
    assert active["max"] > 1, "loader calls did not overlap"
    assert active["max"] <= MAX_FETCH_WORKERS
    # 6 x 0.2s sequentially would be 1.2s.
    assert elapsed < 0.7, f"catalog fetch took {elapsed:.2f}s — not parallel"


def test_catalog_cache_ttl_serves_repeat_calls_and_refreshes():
    """Repeated catalog access hits the TTL cache; expiry rebuilds once."""
    from food_mcp.skills_extension import CatalogCache

    clock = {"t": 100.0}
    calls = []

    def loader(name):
        calls.append(name)
        return f"# {name}\n", True

    cache = CatalogCache(
        {"alpha": "A", "beta": "B"},
        loader,
        ttl_seconds=300.0,
        max_workers=2,
        clock=lambda: clock["t"],
    )

    first = cache.get()
    assert len(calls) == 2
    second = cache.get()
    assert second is first
    assert len(calls) == 2, "cache miss on immediate repeat"

    clock["t"] += 299.0
    assert cache.get() is first
    assert len(calls) == 2

    clock["t"] += 2.0
    third = cache.get()
    assert third is not first
    assert len(calls) == 4

    cache.invalidate()
    cache.get()
    assert len(calls) == 6


def test_extension_caches_catalog_across_protocol_calls():
    """Repeated skills/list calls over the protocol build the catalog once."""
    import food_mcp.skills_extension as ext
    from mcp.server.mcpserver import MCPServer

    calls = []

    def loader(name):
        calls.append(name)
        return f"# {name}\n", True

    srv = MCPServer(
        "mini-skills",
        extensions=[ext.build_skills_extension({"alpha": "A", "beta": "B"}, loader)],
    )

    async def _go():
        async with Client(
            srv,
            client_info=Implementation(name="claude-code", version="9.9.9"),
            extensions=[SkillsClientExtension()],
        ) as client:
            skills = client.extension(SkillsClientExtension)
            first = await skills.list_skills()
            second = await skills.list_skills()
            return first, second

    first, second = asyncio.run(_go())
    assert {s.uri for s in first.skills} == {
        "skill://alpha/SKILL.md",
        "skill://beta/SKILL.md",
    }
    assert {s.uri for s in second.skills} == {s.uri for s in first.skills}
    assert sorted(calls) == ["alpha", "beta"], f"catalog rebuilt: {calls}"


def test_server_instructions_prefer_native_extension():
    instructions = (server.mcp.instructions or "").lower()
    assert "io.modelcontextprotocol/skills" in instructions
    assert "skills/list" in instructions
    assert "skill://" in instructions
    assert "fall back" in instructions
    assert "skills_list" in instructions and "skill_read" in instructions


def test_legacy_tool_descriptions_mark_fallback():
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    for name in ("skills_list", "skill_read"):
        desc = (tools[name].description or "").lower()
        assert "io.modelcontextprotocol/skills" in desc, name
        assert "fallback" in desc, name
