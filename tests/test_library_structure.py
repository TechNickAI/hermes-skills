"""Structural guarantees for the skill library.

These enforce the properties a consumer actually depends on: the manifest is
honest, packs are meaningful, and nothing here leaks fleet identity. Content
quality is a review concern; this file guards the mechanical invariants that
silently rot.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
MANIFEST = SKILLS / "MANIFEST.yaml"

# A pack is a top-level grouping under skills/. Adding one is a deliberate act,
# so the list is explicit — a stray directory should fail, not silently become
# a pack that agents can tap.
EXPECTED_PACKS = {"core", "engineering", "productivity"}


def skill_dirs() -> list[pathlib.Path]:
    return sorted(
        d
        for pack in SKILLS.iterdir()
        if pack.is_dir()
        for d in pack.iterdir()
        if d.is_dir() and (d / "SKILL.md").exists()
    )


def frontmatter_of(skill: pathlib.Path) -> dict:
    text = (skill / "SKILL.md").read_text()
    match = re.match(r"^---\n(.*?)\n---", text, re.S)
    if not match:
        return {}
    return yaml.safe_load(match.group(1)) or {}


def manifest() -> dict:
    return yaml.safe_load(MANIFEST.read_text())


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------


def test_every_pack_is_expected():
    found = {p.name for p in SKILLS.iterdir() if p.is_dir()}
    assert found == EXPECTED_PACKS, (
        f"Unexpected pack layout: {found ^ EXPECTED_PACKS}. Adding a pack is "
        "deliberate — update EXPECTED_PACKS and the README table together."
    )


def test_no_skill_sits_directly_under_skills():
    """A skill at skills/<name>/ would be invisible to a pack tap."""
    strays = [
        p.name for p in SKILLS.iterdir() if p.is_dir() and (p / "SKILL.md").exists()
    ]
    assert not strays, f"Skills outside a pack (unreachable by tap): {strays}"


def test_skill_names_are_unique_across_packs():
    """Duplicate names are ambiguous once installed — the loader sees one flat
    namespace, regardless of which pack a skill came from."""
    names = [d.name for d in skill_dirs()]
    dupes = {n for n in names if names.count(n) > 1}
    assert not dupes, f"Same skill name in more than one pack: {dupes}"


def test_skill_dir_name_matches_declared_name():
    mismatched = {
        d.name: frontmatter_of(d).get("name")
        for d in skill_dirs()
        if frontmatter_of(d).get("name") != d.name
    }
    assert not mismatched, f"Directory name disagrees with frontmatter name: {mismatched}"


# ---------------------------------------------------------------------------
# Manifest honesty
# ---------------------------------------------------------------------------


def test_manifest_is_not_stale():
    result = subprocess.run(
        [sys.executable, "scripts/generate_manifest.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_manifest_covers_every_skill():
    listed = {e["name"] for e in manifest()["skills"]}
    on_disk = {d.name for d in skill_dirs()}
    assert listed == on_disk, f"Manifest disagrees with disk: {listed ^ on_disk}"


def test_manifest_pack_matches_directory():
    by_name = {e["name"]: e["pack"] for e in manifest()["skills"]}
    for d in skill_dirs():
        assert by_name[d.name] == d.parent.name


def test_works_out_of_the_box_agrees_with_requires():
    """A skill advertising zero setup while declaring requirements sends a
    setup agent to install something that fails on first use."""
    for entry in manifest()["skills"]:
        assert entry["works_out_of_the_box"] == (not entry["requires"]), entry["name"]


# ---------------------------------------------------------------------------
# Frontmatter contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("skill", skill_dirs(), ids=lambda p: f"{p.parent.name}/{p.name}")
def test_skill_declares_version_and_description(skill: pathlib.Path):
    fm = frontmatter_of(skill)
    assert fm, f"{skill.name}: unparseable or missing frontmatter"
    assert fm.get("version"), f"{skill.name}: no version (updates cannot be detected)"
    assert re.match(r"^\d+\.\d+\.\d+$", str(fm["version"])), (
        f"{skill.name}: version {fm['version']!r} is not semver"
    )
    description = str(fm.get("description", "")).strip()
    assert description, f"{skill.name}: no description — it would never be selected"
    assert len(description) > 40, (
        f"{skill.name}: description too thin to route on: {description!r}"
    )


def test_related_skills_resolve_or_are_marked_external():
    have = {d.name for d in skill_dirs()}
    for skill in skill_dirs():
        meta = (frontmatter_of(skill).get("metadata") or {}).get("hermes") or {}
        for name in meta.get("related_skills") or []:
            assert name in have, (
                f"{skill.name} lists related skill {name!r}, which is not in this "
                "repo. Remove it, or note it in a comment as intentionally external."
            )


# ---------------------------------------------------------------------------
# Publication safety
# ---------------------------------------------------------------------------


def test_no_pii_in_any_skill():
    """The repo is public. This is the gate that keeps it publishable."""
    result = subprocess.run(
        [sys.executable, "scripts/pii_scan.py", "skills/"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert "blockers=   0" in result.stdout or "TOTAL blockers=0" in result.stdout, (
        "PII scan found blockers:\n" + result.stdout
    )


# The scanner is the only thing standing between an agent's working notes and a
# public repo, so its boundaries are pinned by example. Each false-positive case
# below is one that actually fired during the migration.
PII_CASES = [
    # (text, should_be_flagged)
    ("the bosun profile owns this", True),
    ("run on cora and sterling", True),
    ("dashboard slug hermes-argus", True),
    ("Ace reboots logged out", True),
    ("APP_PASSWORD_HERMES_BOSUN", True),
    ("ssh ace 'uptime'", True),
    ("/hermes-ace/ dashboard", True),
    ("hermes-cora dashboard", True),
    ("implement the interface cleanly", False),
    ("replace the old value", False),
    ("free workspace on the host", False),
    ("trace the request path", False),
    ("a marketplace listing", False),
    ("hermes-atlas is the new slug", False),
    # Quote-spliced and regex-literal mentions, from a skill that documents
    # this exact matching problem.
    ("com.apple.f'ace'timemessagestored", False),
    ("appapl'ace'holdersyncd", False),
    ("unanchored /hermes|ace/ matched", False),
    # Chat/group identifiers name a specific private room but are not a name,
    # a host, or an IP -- every other rule here missed one that shipped.
    ("routed to -1003705911078 explicitly", True),
    ("chat_id = -1000000000000  # placeholder", False),
    ("use -1001234567890 in examples", False),
    # Commit/build identifiers correlate a public artifact with private history.
    ("running releases/standalone-2fc1229", True),
    ("at 7a8589e782427398f6acfa62d5078a17a9b20286", True),
    ("see releases/standalone-<sha>", False),
    # First name alone, possessive included; the public org name is not a person.
    ("when Nick asks for a review", True),
    ("Nick's exact framing", True),
    ("install from TechNickAI/hermes-skills", False),
    ("pick a nickname for the host", False),
    ("account jbudding needs a sweep", True),
    # Private orgs and repos, and the common words they collide with.
    ("swept carmentacollective/fiddler#60", True),
    ("the antevorta PR", True),
    ("Fiddler's knowledge folder", True),
    ("capture traffic with the Fiddler proxy", False),
    # Personal mailboxes vs documentation placeholders and role senders.
    ("forward to someone.real@gmail.com", True),
    ("iMessage;-;user@icloud.com", False),
    ("from no-reply@accounts.google.com", False),
]

# Exact incident dates are a WARNING, not a blocker, so the blocker-only table
# above cannot see them. CONTRIBUTING has banned these all along; nothing
# enforced it until 299 shipped.
#
# The False cases matter most. A date inside a command, regex, or SQL value is a
# TYPED LITERAL, not prose: rewriting it to "on one occasion" makes an awk filter
# match nothing (a failure check that always reports success) and makes a SQL
# cutoff sort after every real row (DELETE selects the whole table).
INCIDENT_DATE_CASES = [
    ("Measured 2026-08-12: the job died", True),
    ("Verified 2026-08-22 on the host", True),
    ("# learned the hard way, 2026-08-14", True),
    ("ISO column holds 2026-07-27T13:51:00.000Z", False),
    ("cutoff is 2026-01-15 13:51:00", False),
    ("Measured on one run: the job died", False),
]


@pytest.mark.parametrize("text,flagged", INCIDENT_DATE_CASES, ids=lambda v: str(v)[:40])
def test_incident_dates_are_flagged(text, flagged, tmp_path):
    """Bundled code ships with the skill and leaks identically to prose, so the
    probe is a .py file rather than a .md."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import importlib

        pii = importlib.import_module("pii_scan")
        importlib.reload(pii)
    finally:
        sys.path.pop(0)
    probe = tmp_path / "probe.py"
    probe.write_text(text)
    hits = [h for h in pii.scan(probe) if h[1] == "incident-date"]
    assert bool(hits) == flagged, f"{text!r}: expected flagged={flagged}, got {hits}"


@pytest.mark.parametrize(
    "filename,flagged",
    [
        ("bosun-cleanup.md", True),
        ("runner-lessons-2026-07-11.md", False),  # date is a warn, not a blocker
        ("example-cleanup-inventory.md", False),
    ],
)
def test_pii_scanner_checks_filenames(filename, flagged, tmp_path):
    """Content was clean while the filename named the agent; the path is content too."""
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import importlib

        pii = importlib.import_module("pii_scan")
        importlib.reload(pii)
    finally:
        sys.path.pop(0)
    probe = tmp_path / filename
    probe.write_text("nothing identifying here")
    hits = [h for h in pii.scan(probe) if h[0] == "BLOCKER" and h[2] == 0]
    assert bool(hits) == flagged, f"{filename!r}: expected flagged={flagged}, got {hits}"


@pytest.mark.parametrize("text,flagged", PII_CASES, ids=lambda v: str(v)[:40])
def test_pii_scanner_boundaries(text, flagged, tmp_path):
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import importlib

        pii = importlib.import_module("pii_scan")
        importlib.reload(pii)
    finally:
        sys.path.pop(0)
    probe = tmp_path / "probe.py"
    probe.write_text(text)
    # Any BLOCKER counts. Scoping this to one rule name let a whole class of
    # leak (chat ids, commit SHAs) pass the suite because no rule owned it.
    hits = [h for h in pii.scan(probe) if h[0] == "BLOCKER"]
    assert bool(hits) == flagged, f"{text!r}: expected flagged={flagged}, got {hits}"


def test_catalog_helpers_keep_trigger_and_behavior_distinct():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import importlib

        generator = importlib.import_module("generate_manifest")
        importlib.reload(generator)
    finally:
        sys.path.pop(0)
    description = (
        "Use when auditing a skill library for broken routing. "
        "Audits the resolved enabled index and reports reversible fixes."
    )
    assert generator.use_when(description) == (
        "auditing a skill library for broken routing."
    )
    assert generator.first_sentence(description) == (
        "Audits the resolved enabled index and reports reversible fixes."
    )


# ---------------------------------------------------------------------------
# README catalog
# ---------------------------------------------------------------------------

README = ROOT / "README.md"

# A catalog row: | `name` | description | requirements |
CATALOG_ROW = re.compile(r"^\|\s*`([a-z0-9-]+)`\s*\|[^|]*\|\s*(.*?)\s*\|\s*$", re.M)


def catalog_rows() -> dict[str, str]:
    return {m.group(1): m.group(2) for m in CATALOG_ROW.finditer(README.read_text())}


def test_readme_catalog_lists_every_skill():
    """The README table is what a human reads instead of the manifest. If a
    skill is missing from it, the library looks smaller than it is."""
    listed = set(catalog_rows())
    actual = {e["name"] for e in manifest()["skills"]}
    assert listed == actual, (
        f"missing from README: {sorted(actual - listed)}; "
        f"in README but not the library: {sorted(listed - actual)}"
    )


# Each manifest requirement maps to the token(s) its README row must contain.
# A compound "A and B" requirement lists both: naming only one lets the other
# disappear from the README without failing anything.
# This is an explicit table rather than a heuristic: deriving a keyword from
# prose yielded useless keys ("read", "network", "full") that a substring check
# would satisfy while the real dependency went undocumented. A new requirement
# fails the test below until it is declared here, which is the point.
REQUIREMENT_KEYS = {
    "env: XAI_API_KEY (xAI console)": "XAI_API_KEY",
    "env: TELEGRAM_BOT_TOKEN (for the living board)": "TELEGRAM_BOT_TOKEN",
    "env: VAPI_API_KEY (Vapi dashboard \u2192 API Keys, private key)": "VAPI_API_KEY",
    "Python 3.9+ (stdlib only, no third-party packages)": "Python 3.9+",
    "Read access to the target agent's HERMES_HOME": "HERMES_HOME",
    "gh CLI, authenticated": "`gh` CLI",
    "At least one of the claude, codex or agy CLIs, installed and signed in": "`claude`",
    "git": "git",
    "chromium binary on PATH (or CHROMIUM_BIN) for local rasterize": "chromium",
    "network access to a Kroki host (KROKI_BASE) and QuickChart (QUICKCHART_BASE)": [
        "Kroki",
        "QuickChart",
    ],
    "host services: Caddy + PM2": ["Caddy", "PM2"],
    "Tailscale Serve/Funnel": "Tailscale",
    "Hermes delegation toolset enabled": "Hermes-native",
    "Hermes cron + delegation toolsets enabled": ["Hermes-native", "cron"],
    "email CLI: gog or himalaya": "himalaya",
    "gog CLI, authorized via `gog auth login`": "`gog` CLI",
    "gog CLI, authorized for Google Sheets and Drive": "`gog` CLI",
    "python3": "python3",
    "pdftoppm (poppler-utils), for multipage visual QA rasterization": "pdftoppm",
    "uv, to run the XLSX verification snippets": "uv",
    "openpyxl, via `uv run --with openpyxl` (not a standing install)": "openpyxl",
    "pandoc (for markdown conversion)": "pandoc",
    "macOS with Messages.app signed into iMessage": ["macOS", "Messages.app"],
    "BlueBubbles server app (installed by scripts/setup-bluebubbles.sh)": "BlueBubbles",
    "Full Disk Access granted by hand (macOS permission prompts cannot be scripted)": "Full Disk Access",
    "python3 with the requests package": "requests",
    "env: FIELDY_API_KEY (Fieldy app \u2192 Settings \u2192 Developer Settings)": "FIELDY_API_KEY",
}


def test_every_requirement_has_a_declared_readme_key():
    """A requirement with no entry above would be silently unchecked."""
    undeclared = {
        req
        for entry in manifest()["skills"]
        for req in entry["requires"]
        if req not in REQUIREMENT_KEYS
    }
    assert not undeclared, (
        f"add these to REQUIREMENT_KEYS with the token their README row must "
        f"contain: {sorted(undeclared)}"
    )


def test_readme_catalog_declares_every_requirement():
    """Every hard requirement in the manifest must be visible in the README
    row. A row that understates its needs tells a reader the skill is ready
    when its first run will fail.
    """
    rows = catalog_rows()
    for entry in manifest()["skills"]:
        row = rows.get(entry["name"], "")
        for req in entry["requires"]:
            keys = REQUIREMENT_KEYS.get(req)
            if keys is None:
                continue  # reported by the test above
            for key in [keys] if isinstance(keys, str) else keys:
                assert key.lower() in row.lower(), (
                    f"{entry['name']}: README row does not mention {key!r} "
                    f"(from requirement {req!r})\n  row: {row!r}"
                )
