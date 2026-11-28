"""Reserve d'images pre-generees (Artistly) : seule source d'images du blog.

Artistly n'a pas d'API et ses conditions interdisent les scripts : les images sont creees a la
main, par une personne, puis deposees dans `reserve/` avec `reserve/manifest.csv`
(colonnes : file,name,theme,tags,qa). Ce module ne fait **aucun appel reseau** et ne produit
**jamais** de substitut externe (plus de placehold.co) :

1. choix par mots du sujet (nom > mots-cles > theme) parmi les images `qa = ok` ;
2. sinon une image du theme `neutral` ;
3. sinon `ReserveShortage` : l'article attend, et le sujet manquant est ajoute a
   `reserve/missing_subjects.json` (format `themes.json` de `tools/artgen.py plan`) pour une
   prochaine seance Artistly humaine.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESERVE_DIR = PROJECT_ROOT / "reserve"
MISSING_FILE = "missing_subjects.json"
MISSING_THEME = "blog_missing"
NEUTRAL = "neutral"
SIZE = (1200, 675)
THUMB = (600, 338)
BACKGROUND = (255, 244, 224)
MARGIN = 0.06
_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = frozenset(
    "the and for with from that this your you are les des une pour avec dans sur par aux "
    "and image photo picture style cartoon kawaii".split()
)


class ReserveShortage(RuntimeError):  # noqa: N818 - un etat, pas seulement une erreur
    """Aucune image convenable dans la reserve : l'article attend."""


@dataclass(frozen=True)
class Entry:
    file: str
    name: str
    theme: str
    tags: str
    path: Path


def words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOP}


def load_manifest(root: Path | None = None) -> list[Entry]:
    """Images utilisables (audit `ok`, fichier present, dans le dossier de la reserve)."""
    base = Path(root) if root is not None else RESERVE_DIR
    manifest = base / "manifest.csv"
    if not manifest.is_file():
        return []
    out: list[Entry] = []
    with manifest.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            rel = (row.get("file") or "").strip()
            if not rel or (row.get("qa") or "").strip() != "ok":
                continue
            path = (base / rel).resolve()
            if not path.is_relative_to(base.resolve()) or not path.is_file():
                continue
            out.append(
                Entry(
                    rel,
                    (row.get("name") or "").strip(),
                    (row.get("theme") or "").strip(),
                    (row.get("tags") or "").strip(),
                    path,
                )
            )
    return sorted(out, key=lambda e: (e.theme, e.name, e.file))


def _score(entry: Entry, subject: set[str]) -> int:
    return (
        3 * len(subject & words(entry.name))
        + 2 * len(subject & words(entry.tags))
        + len(subject & words(entry.theme))
    )


def choose(subject: str, idx: int, entries: list[Entry], used: set[str] | None = None) -> Entry | None:
    """Meilleure image pour le sujet, sinon une image neutre ; None si la reserve n'a rien."""
    used = used or set()
    wanted = words(subject)
    scored = [(s, e) for e in entries if e.theme != NEUTRAL and (s := _score(e, wanted)) > 0]
    pool = sorted(scored, key=lambda t: (-t[0], t[1].file))
    if pool:
        best = pool[0][0]
        top = [e for s, e in pool if s == best]
        fresh = [e for e in top if e.file not in used] or top
        pick = int(hashlib.sha256(f"{subject}:{idx}".encode()).hexdigest(), 16)
        return fresh[pick % len(fresh)]
    neutral = [e for e in entries if e.theme == NEUTRAL]
    if neutral:
        fresh = [e for e in neutral if e.file not in used] or neutral
        return fresh[idx % len(fresh)]
    return None


def compose(entry: Entry, out_path: Path, thumb_path: Path | None = None) -> None:
    """Pose l'image sur un fond de marque en 1200x675 WEBP, sans la rogner."""
    from PIL import Image  # noqa: PLC0415

    with Image.open(entry.path) as src:
        art = src.convert("RGBA")
    box = (int(SIZE[0] * (1 - 2 * MARGIN)), int(SIZE[1] * (1 - 2 * MARGIN)))
    art.thumbnail(box)
    canvas = Image.new("RGB", SIZE, BACKGROUND)
    canvas.paste(art, ((SIZE[0] - art.width) // 2, (SIZE[1] - art.height) // 2), art)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, "WEBP", quality=85, optimize=True, method=6)
    if thumb_path is not None:
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        canvas.resize(THUMB).save(thumb_path, "WEBP", quality=80, optimize=True)


def note_missing(subject: str, root: Path | None = None) -> Path:
    """Ajoute le sujet a la liste pour une seance Artistly humaine (sans doublon)."""
    base = Path(root) if root is not None else RESERVE_DIR
    path = base / MISSING_FILE
    data: dict = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    theme = data.setdefault(MISSING_THEME, {"label": "Blog - sujets manquants", "items": []})
    item = re.sub(r"\s+", " ", subject).strip()[:80]
    if item and item.lower() not in {i.lower() for i in theme["items"]}:
        theme["items"].append(item)
    data["_doc"] = (
        "Sujets du blog sans image dans la reserve : a creer a la main dans Artistly "
        "(tools/artgen.py plan --themes blog_missing), puis ajouter les fichiers a "
        "reserve/manifest.csv. Aucun script ne doit appeler Artistly."
    )
    base.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def reserve_image(
    subject: str,
    idx: int,
    out_path: Path,
    thumb_path: Path | None = None,
    used: set[str] | None = None,
    root: Path | None = None,
    topic: str = "",
) -> str:
    """Compose l'image de la reserve pour `subject` ; ReserveShortage si la reserve n'a rien.

    `topic` (sujet general de l'article) sert aussi de recherche et de libelle des manquants.
    """
    entries = load_manifest(root)
    entry = choose(f"{subject} {topic}", idx, entries, used)
    if entry is None:
        note_missing(topic or subject, root)
        raise ReserveShortage(f"reserve vide ou sans image neutre pour : {(topic or subject)[:60]}")
    if entry.theme == NEUTRAL:  # image de secours : le vrai sujet reste a creer
        note_missing(topic or subject, root)
    compose(entry, out_path, thumb_path)
    if used is not None:
        used.add(entry.file)
    return entry.file


def relative_to_project(path: Path) -> str:
    return os.path.relpath(path, PROJECT_ROOT).replace("\\", "/")
