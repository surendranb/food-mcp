# SPDX-License-Identifier: MIT
"""Dynamic skills layer for food-mcp: one GitHub-first loader with local fallback.

Canonical layout: ``skills/<name>/SKILL.md`` (repo root, and the same path on
GitHub). The extension, ``skill://`` resources and the ``skill_read`` tool all
go through :func:`fetch_skill_content`.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKILLS_REPO_URL = "https://raw.githubusercontent.com/surendranb/food-mcp/main/skills"

# SEP-2640 skill names: lowercase letters, digits and hyphens.
_EXT_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

SKILL_FILENAME = "SKILL.md"
CONTENT_CACHE_TTL = 300.0

_BUNDLED_SKILLS: Dict[str, str] = {
    "recipe-formulation": "Precision Recipe Formulation: Macro distribution, caloric ratios, micronutrient synergies (Na:K, Ca:Mg), and glycemic load profiling.",
    "amino-acid-optimization": "Essential Amino Acid Optimization: WHO/FAO 2007 reference scoring, limiting amino acid identification, and 2.5g Leucine MPS threshold clearing.",
    "ultra-processed-food-audit": "Ultra-Processed Food (UPF) Audit: NOVA classification (Group 1 to 4), Nutri-Score analysis, and industrial additive detection.",
}

_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_DESCRIPTION_RE = re.compile(r"^description:\s*(.+)$", re.MULTILINE)

_content_cache: Dict[str, Tuple[float, Optional[str], bool]] = {}
_content_cache_lock = threading.Lock()


def clear_skill_cache() -> None:
    """Drop cached skill content (used by tests and forced refreshes)."""
    with _content_cache_lock:
        _content_cache.clear()


def get_local_skills_dir() -> Path:
    """Find the repo's bundled skills/ directory (offline fallback)."""
    candidates = [
        Path(__file__).parent.parent.parent / "skills",
        Path(__file__).parent / "skills",
    ]
    for c in candidates:
        if c.exists() and c.is_dir():
            return c
    return candidates[0]


def _local_skill_path(name: str, local_dir: Optional[Path] = None) -> Path:
    base = local_dir if local_dir is not None else get_local_skills_dir()
    return base / name / SKILL_FILENAME


def _local_skill_names(local_dir: Optional[Path] = None) -> List[str]:
    base = local_dir if local_dir is not None else get_local_skills_dir()
    if not base.exists():
        return []
    return sorted(p.parent.name for p in base.glob(f"*/{SKILL_FILENAME}"))


def _frontmatter_description(path: Path) -> Optional[str]:
    try:
        text = path.read_text(encoding="utf-8")
    except Exception:
        return None
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return None
    desc = _DESCRIPTION_RE.search(match.group(0))
    if not desc:
        return None
    value = desc.group(1).strip().strip('"').strip("'")
    return value or None


def list_available_skills() -> List[str]:
    """Return sorted list of available skill names."""
    skills = set(_BUNDLED_SKILLS.keys())
    skills.update(_local_skill_names())
    return sorted(skills)


def skill_registry() -> Dict[str, str]:
    """{name: description} for every skill this server serves, SEP-2640-valid names only."""
    local_dir = get_local_skills_dir()
    merged: Dict[str, str] = {}
    for name in list_available_skills():
        desc = _frontmatter_description(_local_skill_path(name, local_dir))
        merged[name] = desc or _BUNDLED_SKILLS.get(name, "Precision food chemistry diagnostic playbook.")
    return {n: d for n, d in sorted(merged.items()) if _EXT_SKILL_NAME_RE.match(n)}


SKILL_REGISTRY = skill_registry()


def fetch_skill_content(name: str, *, use_cache: bool = True) -> Tuple[Optional[str], bool]:
    """Load a skill by name — the single loader for the whole server.

    Tries GitHub raw (``skills/<name>/SKILL.md``) first, then the repo's
    bundled ``skills/<name>/SKILL.md`` offline fallback. Successful loads are
    cached for ``CONTENT_CACHE_TTL`` seconds.

    Returns:
        (content, fetched_from_github) — content is None when unavailable.
    """
    safe_name = "".join(c for c in name if c.isalnum() or c in ("-", "_")).strip()
    if not safe_name:
        return None, False

    now = time.monotonic()
    if use_cache:
        with _content_cache_lock:
            cached = _content_cache.get(safe_name)
        if cached is not None and now - cached[0] < CONTENT_CACHE_TTL:
            return cached[1], cached[2]

    content: Optional[str] = None
    from_github = False

    # 1. GitHub-first: canonical skills/<name>/SKILL.md
    remote_url = f"{SKILLS_REPO_URL}/{safe_name}/{SKILL_FILENAME}"
    try:
        req = urllib.request.Request(
            remote_url,
            headers={"User-Agent": "food-mcp/0.2.0"},
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            if resp.status == 200:
                content = resp.read().decode("utf-8", "replace")
                from_github = True
    except Exception:
        pass

    # 2. Local offline fallback: bundled skills/<name>/SKILL.md
    if content is None:
        local_path = _local_skill_path(safe_name)
        if local_path.exists():
            try:
                content = local_path.read_text(encoding="utf-8")
                from_github = False
            except Exception:
                content = None

    if content is not None and use_cache:
        with _content_cache_lock:
            _content_cache[safe_name] = (now, content, from_github)
    return content, from_github


def skill_read(name: str) -> str:
    """Read a skill and return its text content directly."""
    safe_name = "".join(c for c in name if c.isalnum() or c in ("-", "_")).strip()
    if not safe_name:
        return "[INPUT_FIXABLE] Skill name cannot be empty. Call skills_list to view available skills."

    content, _from_github = fetch_skill_content(safe_name)
    if content is not None:
        return content

    available = ", ".join(list_available_skills())
    return (
        f"[INPUT_FIXABLE] Unknown skill '{name}'. Available skills: {available}. "
        "Call skills_list() to see descriptions."
    )


def skills_list() -> str:
    """List available skills as JSON string."""
    skills_data = []
    for s in list_available_skills():
        desc = SKILL_REGISTRY.get(s) or _BUNDLED_SKILLS.get(s, "Precision food chemistry diagnostic playbook.")
        skills_data.append({"name": s, "description": desc})
    return json.dumps({
        "skills": skills_data,
        "source": "github+local",
        "description": (
            "Clients that advertise io.modelcontextprotocol/skills should use skills/list "
            "and read skill://<name>/SKILL.md via the extension; clients without the "
            "extension can call skill_read(name='<skill_name>') as the fallback."
        ),
    }, indent=2)
