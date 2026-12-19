"""Signale les versions épinglées que Dependabot ne suit pas et qui ont pris du retard.

Dependabot lit `uv.lock` et les actions GitHub. Il ne voit pas une version écrite comme une
simple valeur : celles-là sont listées dans `PINS` et comparées ici aux versions publiées.

Sortie : un rapport Markdown sur la sortie standard, vide quand tout est à jour.
Bibliothèque standard seulement, pour tourner sans rien installer :

    uv run --no-project scripts/stale_versions.py
"""

import json
import os
import re
import sys
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Une version plus jeune n'est pas proposée : le temps de repérer une version piégée.
# Même délai que le `cooldown` de .github/dependabot.yml.
COOLDOWN_DAYS = 7


@dataclass(frozen=True)
class Pin:
    """Une version écrite en dur : où la lire, et quel dépôt GitHub publie ses versions."""

    name: str
    repository: str
    file: str
    pattern: str  # expression régulière dont le premier groupe capture la version


PINS = (
    Pin(
        name="gitleaks (CI)",
        repository="gitleaks/gitleaks",
        file=".github/workflows/ci.yml",
        pattern=r'GITLEAKS_VERSION: "([\d.]+)"',
    ),
    Pin(
        name="uv (CI)",
        repository="astral-sh/uv",
        file=".github/workflows/ci.yml",
        pattern=r'^\s+version: "([\d.]+)"',
    ),
    Pin(
        name="uv (workflow des versions)",
        repository="astral-sh/uv",
        file=".github/workflows/versions.yml",
        pattern=r'^\s+version: "([\d.]+)"',
    ),
)


@dataclass(frozen=True)
class Stale:
    pin: Pin
    current: str
    latest: str


class PinNotFound(Exception):
    """Le fichier a changé de forme : la version épinglée n'y est plus lisible."""


def pinned_version(pin: Pin, root: Path) -> str:
    match = re.search(pin.pattern, (root / pin.file).read_text(), flags=re.MULTILINE)
    if match is None:
        raise PinNotFound(f"{pin.name} : version introuvable dans {pin.file}")
    return match.group(1)


def latest_mature_version(releases: list[dict], today: datetime, cooldown_days: int) -> str | None:
    """La plus haute version stable publiée depuis au moins `cooldown_days` jours."""
    limit = today - timedelta(days=cooldown_days)
    mature = [
        release["tag_name"].removeprefix("v")
        for release in releases
        if not release["prerelease"]
        and not release["draft"]
        and datetime.fromisoformat(release["published_at"]) <= limit
    ]
    return max(mature, key=_as_numbers, default=None)


def is_behind(current: str, latest: str) -> bool:
    return _as_numbers(current) < _as_numbers(latest)


def _as_numbers(version: str) -> tuple[int, ...]:
    """« 0.13.10 » devient (0, 13, 10) : comparé comme du texte, il passerait avant « 0.13.9 »."""
    return tuple(int(part) for part in version.split("."))


def report(stale: list[Stale]) -> str:
    if not stale:
        return ""
    lines = [
        "Ces versions sont écrites en dur et Dependabot ne les suit pas.",
        f"Une version publiée depuis moins de {COOLDOWN_DAYS} jours n'est pas proposée.",
        "",
        "| Outil | Fichier | Épinglée | Disponible | Notes de version |",
        "|---|---|---|---|---|",
    ]
    lines += [
        f"| {item.pin.name} | `{item.pin.file}` | {item.current} | **{item.latest}** "
        f"| https://github.com/{item.pin.repository}/releases |"
        for item in stale
    ]
    lines += ["", "Cette issue est réécrite chaque lundi, et fermée quand tout est à jour."]
    return "\n".join(lines) + "\n"


def fetch_releases(repository: str) -> list[dict]:
    """Les 30 dernières publications du dépôt, par l'API de GitHub."""
    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}/releases?per_page=30",
        headers={"Accept": "application/vnd.github+json"},
    )
    # Sans jeton, GitHub limite à 60 requêtes par heure : assez en local, juste en CI.
    if token := os.environ.get("GH_TOKEN"):
        request.add_header("Authorization", f"Bearer {token}")
    # S310 : l'adresse est construite ici, toujours en https ; aucun autre schéma possible.
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        return json.load(response)


def find_stale(root: Path, today: datetime) -> list[Stale]:
    repositories = {pin.repository for pin in PINS}
    releases = {repository: fetch_releases(repository) for repository in repositories}
    stale = []
    for pin in PINS:
        current = pinned_version(pin, root)
        latest = latest_mature_version(releases[pin.repository], today, COOLDOWN_DAYS)
        if latest is not None and is_behind(current, latest):
            stale.append(Stale(pin, current, latest))
    return stale


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    sys.stdout.write(report(find_stale(root, datetime.now(UTC))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
