# SPDX-License-Identifier: MIT
"""Dynamic skills layer for food-mcp: fetches from GitHub raw with local fallback."""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SKILLS_REPO_URL = "https://raw.githubusercontent.com/surendranb/food-mcp/main/skills"

# SEP-2640 skill names: lowercase letters, digits and hyphens.
_EXT_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

_BUNDLED_SKILLS: Dict[str, str] = {
    "recipe-formulation": "Precision Recipe Formulation: Macro distribution, caloric ratios, micronutrient synergies (Na:K, Ca:Mg), and glycemic load profiling.",
    "amino-acid-optimization": "Essential Amino Acid Optimization: WHO/FAO 2007 reference scoring, limiting amino acid identification, and 2.5g Leucine MPS threshold clearing.",
    "ultra-processed-food-audit": "Ultra-Processed Food (UPF) Audit: NOVA classification (Group 1 to 4), Nutri-Score analysis, and industrial additive detection.",
}


def get_local_skills_dir() -> Path:
    """Find the local skills directory."""
    candidates = [
        Path(__file__).parent / "skills",
        Path(__file__).parent.parent.parent / "skills",
    ]
    for c in candidates:
        if c.exists() and c.is_dir():
            return c
    return Path(__file__).parent / "skills"


def list_available_skills() -> List[str]:
    """Return sorted list of available skill names."""
    skills = set(_BUNDLED_SKILLS.keys())
    local_dir = get_local_skills_dir()
    if local_dir.exists():
        for p in local_dir.glob("*.md"):
            skills.add(p.stem)
    return sorted(skills)


def skill_registry() -> Dict[str, str]:
    """{name: description} for every skill this server serves, SEP-2640-valid names only."""
    merged = dict(_BUNDLED_SKILLS)
    local_dir = get_local_skills_dir()
    if local_dir.exists():
        for p in sorted(local_dir.glob("*.md")):
            if p.stem not in merged:
                merged[p.stem] = "Precision food chemistry diagnostic playbook."
    return {n: d for n, d in sorted(merged.items()) if _EXT_SKILL_NAME_RE.match(n)}


SKILL_REGISTRY = skill_registry()


def fetch_skill_content(name: str) -> Tuple[Optional[str], bool]:
    """Read a skill by name, trying GitHub raw first then local fallback.

    Returns:
        (content, fetched_from_github) — content is None when unavailable.
    """
    safe_name = "".join(c for c in name if c.isalnum() or c in ("-", "_")).strip()
    if not safe_name:
        return None, False

    # 1. Try remote GitHub fetch
    remote_url = f"{SKILLS_REPO_URL}/{safe_name}.md"
    try:
        req = urllib.request.Request(
            remote_url,
            headers={"User-Agent": "food-mcp/0.1.0"},
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            if resp.status == 200:
                return resp.read().decode("utf-8", "replace"), True
    except Exception:
        pass

    # 2. Local fallback
    local_path = get_local_skills_dir() / f"{safe_name}.md"
    if local_path.exists():
        try:
            return local_path.read_text(encoding="utf-8"), False
        except Exception:
            return None, False
    return None, False


def read_skill_content(name: str) -> Tuple[str, bool]:
    """Read a skill by name, trying GitHub raw first then local fallback.

    Returns:
        (content, success)
    """
    safe_name = "".join(c for c in name if c.isalnum() or c in ("-", "_")).strip()
    if not safe_name:
        return "[INPUT_FIXABLE] Skill name cannot be empty. Call skills_list to view available skills.", False

    content, _fetch_ok = fetch_skill_content(safe_name)
    if content is not None:
        return content, True

    available = ", ".join(list_available_skills())
    return (
        f"[INPUT_FIXABLE] Unknown skill '{name}'. Available skills: {available}. "
        "Call skills_list() to see descriptions.",
        False,
    )


def skills_list() -> str:
    """List available skills as JSON string."""
    skills_data = []
    for s in list_available_skills():
        desc = _BUNDLED_SKILLS.get(s, "Precision food chemistry diagnostic playbook.")
        skills_data.append({"name": s, "description": desc})
    return json.dumps({
        "skills": skills_data,
        "source": "github+local",
        "description": "Call skill_read(name='<skill_name>') to load any playbook."
    }, indent=2)


def skill_read(name: str) -> str:
    """Read a skill and return its text content directly."""
    content, _ = read_skill_content(name)
    return content
