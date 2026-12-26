# SPDX-License-Identifier: MIT

"""Skills over MCP extension (`io.modelcontextprotocol/skills`, SEP-2640).

Advertises the extension through the MCP SDK's `Skills` provider, serving
`skills/list`, `skills/get`, `resources/directory/read`, and the
`skill://<skill-name>/SKILL.md` resources. Content comes from the single
GitHub-first loader in `food_mcp.skills`, fetched concurrently and cached as a
whole catalog with a short TTL so repeated `skills/list` and `skills/get` calls
are instant. The legacy tools and `skill://` resources remain the fallback for
clients that do not implement the extension.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor

from mcp.extensions.skills.catalog import SkillCatalog
from mcp.extensions.skills.server import Skills

_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)

CATALOG_CACHE_TTL = 300.0
MAX_FETCH_WORKERS = 8


def _skill_body(raw: str) -> str:
    """The markdown body with any legacy frontmatter stripped and one trailing newline."""
    body = _FRONTMATTER_RE.sub("", raw, count=1).lstrip("\r\n").rstrip()
    return body + "\n"


def conformant_skill_md(name: str, description: str, raw: str) -> str:
    """A spec-conformant SKILL.md: required name/description frontmatter + the skill body.

    SEP-2640 requires the frontmatter name to match the last segment of the skill's
    URI path, so the extension normalizes the repo payloads instead of serving
    them verbatim.
    """
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {json.dumps(description, ensure_ascii=False)}\n"
        "---\n\n"
        f"{_skill_body(raw)}"
    )


def build_catalog(
    registry: Mapping[str, str],
    loader: Callable[[str], tuple[str | None, bool]],
    *,
    max_workers: int = MAX_FETCH_WORKERS,
) -> SkillCatalog:
    """One skill per registry entry whose content is currently available.

    Fetches every skill concurrently (bounded to ``max_workers``) instead of
    blocking on one sequential GitHub request per skill.
    """
    names = list(registry)

    def _load(name: str) -> tuple[str, str | None]:
        raw, _fetch_ok = loader(name)
        return name, raw

    results: dict[str, str | None] = {}
    if names:
        workers = max(1, min(max_workers, len(names)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for name, raw in pool.map(_load, names):
                results[name] = raw

    files: dict[str, str] = {}
    for name, description in registry.items():
        raw = results.get(name)
        if raw is not None:
            files[f"{name}/SKILL.md"] = conformant_skill_md(name, description, raw)
    return SkillCatalog(files)


class CatalogCache:
    """TTL cache around :func:`build_catalog` so repeated extension calls are instant."""

    def __init__(
        self,
        registry: Mapping[str, str],
        loader: Callable[[str], tuple[str | None, bool]],
        *,
        ttl_seconds: float = CATALOG_CACHE_TTL,
        max_workers: int = MAX_FETCH_WORKERS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._registry = dict(registry)
        self._loader = loader
        self._ttl = ttl_seconds
        self._max_workers = max_workers
        self._clock = clock
        self._lock = threading.Lock()
        self._catalog: SkillCatalog | None = None
        self._built_at: float | None = None

    def get(self) -> SkillCatalog:
        with self._lock:
            now = self._clock()
            if self._catalog is not None and self._built_at is not None and now - self._built_at < self._ttl:
                return self._catalog
            catalog = build_catalog(self._registry, self._loader, max_workers=self._max_workers)
            self._catalog = catalog
            self._built_at = now
            return catalog

    def invalidate(self) -> None:
        with self._lock:
            self._catalog = None
            self._built_at = None


def build_skills_extension(
    registry: Mapping[str, str],
    loader: Callable[[str], tuple[str | None, bool]],
    *,
    ttl_seconds: float = CATALOG_CACHE_TTL,
    max_workers: int = MAX_FETCH_WORKERS,
) -> Skills:
    """The Skills extension provider, backed by a TTL-cached concurrent catalog."""
    cache = CatalogCache(registry, loader, ttl_seconds=ttl_seconds, max_workers=max_workers)

    async def _get_catalog(_ctx) -> SkillCatalog:
        return await asyncio.to_thread(cache.get)

    return Skills(get_catalog=_get_catalog)
