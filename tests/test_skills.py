# SPDX-License-Identifier: MIT
"""Unit tests for the single GitHub-first skills loader and canonical layout."""

import json
from pathlib import Path

import pytest

import food_mcp.skills as skills_mod
from food_mcp.skills import (
    clear_skill_cache,
    fetch_skill_content,
    get_local_skills_dir,
    list_available_skills,
    skill_read,
    skills_list,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXPECTED = {
    "recipe-formulation",
    "amino-acid-optimization",
    "ultra-processed-food-audit",
}


@pytest.fixture(autouse=True)
def _offline_and_clean_cache(monkeypatch):
    def _offline(*a, **k):
        raise OSError("offline (test)")

    monkeypatch.setattr(skills_mod.urllib.request, "urlopen", _offline)
    clear_skill_cache()
    yield
    clear_skill_cache()


def test_list_available_skills():
    """Verify that all three core skills are discovered."""
    skills = list_available_skills()
    for name in EXPECTED:
        assert name in skills


def test_skills_list_json():
    """Verify skills_list returns valid JSON with descriptions."""
    out = skills_list()
    data = json.loads(out)
    assert "skills" in data
    names = {s["name"] for s in data["skills"]}
    assert EXPECTED <= names
    assert "io.modelcontextprotocol/skills" in data["description"]


def test_skill_read_bundled():
    """Verify reading local bundled skill markdown content."""
    content = skill_read("recipe-formulation")
    assert "Precision Recipe Formulation" in content
    assert "Na:K" in content or "Sodium-to-Potassium" in content
    assert "Glycemic Load" in content

    aa_content = skill_read("amino-acid-optimization")
    assert "WHO/FAO 2007" in aa_content
    assert "Leucine" in aa_content

    upf_content = skill_read("ultra-processed-food-audit")
    assert "NOVA" in upf_content


def test_skill_read_unknown():
    """Verify graceful handling for non-existent skill."""
    content = skill_read("non-existent-skill-xyz")
    assert "[INPUT_FIXABLE]" in content
    assert "Unknown skill" in content


def test_single_canonical_layout_no_duplicates():
    """Every skill exists once, at skills/<name>/SKILL.md."""
    local_dir = get_local_skills_dir()
    assert local_dir == REPO_ROOT / "skills"
    assert list(local_dir.glob("*.md")) == []
    assert {p.parent.name for p in local_dir.glob("*/SKILL.md")} == EXPECTED
    # The old duplicated package-local copy is gone.
    assert not (REPO_ROOT / "src" / "food_mcp" / "skills").exists()


def test_loader_reads_canonical_path_and_uses_single_function():
    """The one loader reads skills/<name>/SKILL.md locally and over GitHub."""
    content, from_github = fetch_skill_content("recipe-formulation")
    assert content is not None
    assert from_github is False
    assert content == (REPO_ROOT / "skills" / "recipe-formulation" / "SKILL.md").read_text(encoding="utf-8")

    called = []

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"---\nname: recipe-formulation\ndescription: remote\n---\n\n# Remote\n"

    def _online(req, timeout=None):
        called.append(req.full_url)
        return _Resp()

    skills_mod.urllib.request.urlopen = _online
    try:
        clear_skill_cache()
        remote, from_github = fetch_skill_content("recipe-formulation")
        assert from_github is True
        assert "Remote" in remote
        assert called == [
            "https://raw.githubusercontent.com/surendranb/food-mcp/main/skills/recipe-formulation/SKILL.md"
        ]
    finally:
        clear_skill_cache()


def test_content_cache_avoids_repeat_fetches():
    calls = []

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"# Cached skill\n"

    def _online(req, timeout=None):
        calls.append(req.full_url)
        return _Resp()

    skills_mod.urllib.request.urlopen = _online
    try:
        clear_skill_cache()
        assert fetch_skill_content("recipe-formulation")[0] == "# Cached skill\n"
        assert fetch_skill_content("recipe-formulation")[0] == "# Cached skill\n"
        assert len(calls) == 1
    finally:
        clear_skill_cache()
