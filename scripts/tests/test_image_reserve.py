"""Tests hors ligne de la reserve Artistly : aucune image externe, aucun placeholder, aucun reseau."""

import json
import socket

import pytest
from PIL import Image

import image_reserve as ir

CSV_HEAD = "file,name,theme,tags,qa\n"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("acces reseau interdit : la reserve est locale")

    monkeypatch.setattr(socket.socket, "connect", boom)


def make_png(path, size=(300, 300), color=(10, 120, 200, 255)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", size, color).save(path)


def make_reserve(tmp_path, rows):
    root = tmp_path / "reserve"
    root.mkdir()
    lines = [CSV_HEAD]
    for file, name, theme, tags, qa in rows:
        if file and not file.startswith("../"):
            make_png(root / file)
        lines.append(f"{file},{name},{theme},{tags},{qa}\n")
    (root / "manifest.csv").write_text("".join(lines), encoding="utf-8")
    return root


def test_manifest_keeps_only_ok_existing_files_inside_reserve(tmp_path):
    root = make_reserve(tmp_path, [
        ("a.png", "dinosaur coloring", "animals", "dino", "ok"),
        ("b.png", "unchecked image", "animals", "", "todo"),
        ("../evil.png", "escape", "animals", "", "ok"),
        ("c.png", "castle", "places", "", "ok"),
    ])
    (root / "c.png").unlink()  # declared but missing
    names = [e.file for e in ir.load_manifest(root)]
    assert names == ["a.png"]


def test_header_only_manifest_is_empty(tmp_path):
    root = make_reserve(tmp_path, [])
    assert ir.load_manifest(root) == []
    assert ir.load_manifest(tmp_path / "absent") == []


def test_choose_by_subject_then_neutral_then_none(tmp_path):
    root = make_reserve(tmp_path, [
        ("dino.png", "dinosaur coloring", "animals", "dino jurassic", "ok"),
        ("space.png", "rocket planets", "space", "galaxy", "ok"),
        ("neutral.png", "plain frame", "neutral", "", "ok"),
    ])
    entries = ir.load_manifest(root)
    assert ir.choose("Dinosaur worksheets for kids", 0, entries).file == "dino.png"
    assert ir.choose("Rocket and planets puzzle", 2, entries).file == "space.png"
    assert ir.choose("Winter holiday recipes", 0, entries).file == "neutral.png"
    no_neutral = [e for e in entries if e.theme != ir.NEUTRAL]
    assert ir.choose("Winter holiday recipes", 0, no_neutral) is None
    assert ir.choose("anything", 0, []) is None


def test_choose_prefers_unused_image_among_equal_matches(tmp_path):
    root = make_reserve(tmp_path, [
        ("d1.png", "dinosaur one", "animals", "", "ok"),
        ("d2.png", "dinosaur two", "animals", "", "ok"),
    ])
    entries = ir.load_manifest(root)
    first = ir.choose("dinosaur", 0, entries, used=set())
    second = ir.choose("dinosaur", 1, entries, used={first.file})
    assert first.file != second.file


def test_compose_is_1200x675_on_brand_background_without_cropping(tmp_path):
    root = make_reserve(tmp_path, [("tall.png", "tall subject", "x", "", "ok")])
    make_png(root / "tall.png", size=(300, 900), color=(200, 0, 0, 255))
    entry = ir.load_manifest(root)[0]
    out, thumb = tmp_path / "o" / "img.webp", tmp_path / "o" / "thumbs" / "img.webp"
    ir.compose(entry, out, thumb)
    with Image.open(out) as im:
        assert im.size == ir.SIZE and im.format == "WEBP"
        rgb = im.convert("RGB")
        assert max(abs(a - b) for a, b in zip(rgb.getpixel((5, 5)), ir.BACKGROUND)) <= 6  # coin = fond
        # l'image haute est reduite entiere (jamais rognee) : sa hauteur tient dans 88 % du cadre
        top = next(y for y in range(im.height) if rgb.getpixel((im.width // 2, y))[0] > 150 > rgb.getpixel((im.width // 2, y))[1])
        bottom = max(y for y in range(im.height) if rgb.getpixel((im.width // 2, y))[0] > 150 > rgb.getpixel((im.width // 2, y))[1])
        assert top >= int(ir.SIZE[1] * ir.MARGIN) - 2 and bottom <= ir.SIZE[1] - int(ir.SIZE[1] * ir.MARGIN) + 2
    with Image.open(thumb) as th:
        assert th.size == ir.THUMB


def test_reserve_image_success_marks_used(tmp_path):
    root = make_reserve(tmp_path, [("dino.png", "dinosaur", "animals", "", "ok")])
    used: set[str] = set()
    out = tmp_path / "images" / "post-cover.webp"
    name = ir.reserve_image("dinosaur puzzle", 0, out, tmp_path / "images" / "t.webp", used=used, root=root, topic="Dinosaur")
    assert name == "dino.png" and used == {"dino.png"} and out.is_file()
    assert not (root / ir.MISSING_FILE).exists()  # image trouvee : rien a signaler


def test_shortage_raises_and_lists_subject_once(tmp_path):
    root = make_reserve(tmp_path, [])
    out = tmp_path / "images" / "x.webp"
    for _ in range(2):
        with pytest.raises(ir.ReserveShortage):
            ir.reserve_image("unknown thing", 0, out, root=root, topic="Unknown thing")
    assert not out.exists()  # jamais d'image de remplacement
    data = json.loads((root / ir.MISSING_FILE).read_text(encoding="utf-8"))
    assert data[ir.MISSING_THEME]["items"] == ["Unknown thing"]
    assert "Artistly" in data["_doc"]


def test_neutral_fallback_still_lists_the_real_subject(tmp_path):
    root = make_reserve(tmp_path, [("neutral.png", "plain", "neutral", "", "ok")])
    out = tmp_path / "images" / "y.webp"
    name = ir.reserve_image("zebra safari", 0, out, root=root, topic="Zebra safari")
    assert name == "neutral.png" and out.is_file()
    data = json.loads((root / ir.MISSING_FILE).read_text(encoding="utf-8"))
    assert data[ir.MISSING_THEME]["items"] == ["Zebra safari"]
