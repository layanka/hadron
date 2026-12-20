"""Tests du script `scripts/stale_versions.py`."""

import importlib.util
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "stale_versions.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("stale_versions", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stale = _load_script()

TODAY = datetime(2026, 11, 29, tzinfo=UTC)


def release(tag: str, published: str, *, prerelease: bool = False, draft: bool = False) -> dict:
    return {
        "tag_name": tag,
        "published_at": f"{published}T00:00:00Z",
        "prerelease": prerelease,
        "draft": draft,
    }


# --- Lecture des versions épinglées -------------------------------------------


@pytest.mark.parametrize("pin", stale.PINS, ids=lambda pin: pin.name)
def test_each_pin_is_found_in_the_real_file(pin):
    """Si un fichier change de forme, on veut l'apprendre ici, pas un lundi matin."""
    version = stale.pinned_version(pin, REPO)
    assert re.fullmatch(r"\d+(\.\d+)+", version)


def test_a_missing_pin_is_an_error(tmp_path):
    pin = stale.Pin("outil", "auteur/outil", "fichier.txt", r"outil:([\d.]+)")
    (tmp_path / "fichier.txt").write_text("rien ici\n")
    with pytest.raises(stale.PinNotFound, match=r"fichier\.txt"):
        stale.pinned_version(pin, tmp_path)


# --- Choix de la dernière version mûre ----------------------------------------


def test_newest_release_older_than_the_cooldown_wins():
    releases = [release("v8.31.0", "2026-11-10"), release("v8.32.0", "2026-11-20")]
    assert stale.latest_mature_version(releases, TODAY, cooldown_days=7) == "8.32.0"


def test_a_release_younger_than_the_cooldown_is_ignored():
    releases = [release("v8.32.0", "2026-11-20"), release("v8.33.0", "2026-11-25")]
    assert stale.latest_mature_version(releases, TODAY, cooldown_days=7) == "8.32.0"


def test_a_release_exactly_as_old_as_the_cooldown_counts():
    releases = [release("0.14.0", "2026-11-22")]
    assert stale.latest_mature_version(releases, TODAY, cooldown_days=7) == "0.14.0"


def test_prereleases_and_drafts_are_ignored():
    releases = [
        release("1.0.0", "2026-10-01"),
        release("2.0.0rc1", "2026-10-02", prerelease=True),
        release("3.0.0", "2026-10-03", draft=True),
    ]
    assert stale.latest_mature_version(releases, TODAY, cooldown_days=7) == "1.0.0"


def test_versions_compare_as_numbers_not_as_text():
    releases = [release("0.13.9", "2026-10-01"), release("0.13.10", "2026-10-02")]
    assert stale.latest_mature_version(releases, TODAY, cooldown_days=7) == "0.13.10"


def test_no_mature_release_gives_none():
    assert stale.latest_mature_version([release("1.0.0", "2026-11-28")], TODAY, 7) is None


# --- Retards et rapport --------------------------------------------------------


def test_a_pin_behind_the_latest_version_is_stale():
    assert stale.is_behind("0.13.9", "0.13.10")


def test_a_pin_at_or_ahead_of_the_latest_mature_version_is_not_stale():
    assert not stale.is_behind("0.13.10", "0.13.10")
    # Épinglé à la main sur une version encore dans le délai : ce n'est pas un retard.
    assert not stale.is_behind("0.14.0", "0.13.10")


def test_the_report_is_empty_when_nothing_is_stale():
    assert stale.report([]) == ""


def test_the_report_names_the_tool_the_file_and_both_versions():
    pin = stale.Pin("gitleaks (CI)", "gitleaks/gitleaks", ".github/workflows/ci.yml", r"x")
    text = stale.report([stale.Stale(pin, current="8.30.1", latest="8.33.0")])
    assert "gitleaks (CI)" in text
    assert ".github/workflows/ci.yml" in text
    assert "8.30.1" in text
    assert "8.33.0" in text
    assert "https://github.com/gitleaks/gitleaks/releases" in text
