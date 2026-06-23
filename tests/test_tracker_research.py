"""Tests for tracker_research supergoal helpers (pure, no network)."""

from __future__ import annotations

import tracker_research as tr


def test_normalize_github_slug():
    """normalize_github_slug extracts a repo token and drops .git/blanks."""
    assert tr.normalize_github_slug("owner/repo") == "repo"
    assert tr.normalize_github_slug("myrepo.git") == "myrepo"
    assert tr.normalize_github_slug("") is None
    assert tr.normalize_github_slug(None) is None


def test_looks_like_repo_arg():
    """_looks_like_repo_arg accepts slug-like tokens and rejects flags/blanks."""
    assert tr._looks_like_repo_arg("owner/repo") is True
    assert tr._looks_like_repo_arg("--flag") is False
    assert tr._looks_like_repo_arg("   ") is False
    assert tr._looks_like_repo_arg("noslash") is False


def test_supergoal_lines_from_readme():
    """_supergoal_lines_from_readme prefers goal/purpose lines, else first lines."""
    assert tr._supergoal_lines_from_readme(None) == []
    readme = "intro line\nThe purpose of this tool is X\nmore text"
    out = tr._supergoal_lines_from_readme(readme)
    assert any("purpose" in line.lower() for line in out)


def test_request_with_headers_merges():
    """RequestWithHeaders merges supplied headers onto the request."""
    req = tr.RequestWithHeaders("https://example.com", {"User-Agent": "x"})
    assert req.headers.get("User-Agent") == "x"
