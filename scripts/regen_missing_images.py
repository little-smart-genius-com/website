"""
regen_missing_images.py — Fill ONLY the missing article images, from the Artistly reserve.
No image API and no placeholder (scripts/image_reserve.py): if the reserve has nothing for an
image, it stays missing and its subject is added to reserve/missing_subjects.json.
"""
import os, sys, json, re
from pathlib import Path

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from image_reserve import reserve_image, ReserveShortage  # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')

IMAGES_DIR = "images"


def main():
    print("=" * 60)
    print("  MISSING IMAGES FILLER (Artistly reserve)")
    print("=" * 60)

    with open("articles.json", "r", encoding="utf-8") as f:
        data = json.load(f)
    articles = data.get("articles", data) if isinstance(data, dict) else data

    # Find missing images
    missing = []  # list of (slug, title, category, prefix, timestamp, [missing_indices])
    for art in articles:
        slug = art.get("slug", "")
        title = art.get("title", slug.replace("-", " "))
        category = art.get("category", "Education")
        cover_rel = art.get("image", "")
        if not cover_rel:
            continue
        basename = os.path.basename(cover_rel)
        m = re.match(r'^(.+)-cover-(\d+)\.webp$', basename)
        if not m:
            continue
        prefix, timestamp = m.group(1), m.group(2)
        missing_indices = []
        for i in range(1, 6):
            fname = f"{prefix}-img{i}-{timestamp}.webp"
            if not os.path.exists(os.path.join(IMAGES_DIR, fname)):
                missing_indices.append(i)
        if missing_indices:
            missing.append((slug, title, category, prefix, timestamp, missing_indices))

    total = sum(len(m[5]) for m in missing)
    print(f"\nFound {len(missing)} articles with {total} missing images.\n")

    if total == 0:
        print("All images are present! Nothing to do.")
        return

    filled = 0
    waiting = 0
    for slug, title, category, prefix, timestamp, indices in missing:
        print(f"\n{'─'*60}")
        print(f"📄 {slug} — missing img{indices}")

        # Read the HTML to get h2 context for each image
        html_path = os.path.join("articles", f"{slug}.html")
        concepts = {}
        if os.path.exists(html_path):
            with open(html_path, "r", encoding="utf-8") as f:
                html = f.read()
            h2s = re.findall(r'<h2[^>]*>(.*?)</h2>', html, re.IGNORECASE)
            for idx, h2 in enumerate(h2s, 1):
                concepts[idx] = re.sub(r'<[^>]+>', '', h2).strip()

        used = set()
        for img_idx in indices:
            concept = concepts.get(img_idx, f"Educational activity for {title}")
            filename = f"{prefix}-img{img_idx}-{timestamp}.webp"
            print(f"  🖼️  img{img_idx} (context: {concept[:50]}...)")
            try:
                source = reserve_image(f"{concept} {category} {title}", img_idx,
                                       Path(IMAGES_DIR) / filename, None, used, topic=title)
                print(f"    ✅ {filename} from reserve ({source})")
                filled += 1
            except ReserveShortage as exc:
                waiting += 1
                print(f"    ⏳ {exc} -- stays missing, subject listed in reserve/missing_subjects.json")

    print(f"\n{'='*60}")
    print(f"DONE! Filled {filled}/{total} missing images; {waiting} wait for the reserve.")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
