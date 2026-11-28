"""
Replace ALL article images with images from the pre-generated Artistly reserve (reserve/).

No image API and no placeholder (scripts/image_reserve.py). An article is changed only when the
reserve can provide all of its 6 images (cover + 5 inline); otherwise it is left untouched and its
subject is added to reserve/missing_subjects.json for a human Artistly session.

Run: python scripts/regen_all_images.py
"""
import glob, json, os, re, sys, time
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
POSTS_DIR = os.path.join(PROJECT_ROOT, 'posts')
IMAGES_DIR = os.path.join(PROJECT_ROOT, 'images')

from image_reserve import reserve_image, ReserveShortage  # noqa: E402


def regenerate_article_images(pf):
    with open(pf, 'r', encoding='utf-8') as f:
        d = json.load(f)

    slug = d.get('slug', os.path.basename(pf))
    title = d.get('title', slug)
    category = d.get('category', 'Education')
    ts = int(time.time())
    used = set()
    created = []

    print(f"\n{'=' * 65}")
    print(f"ARTICLE: {title[:65]}")
    print(f"  Slug:     {slug}")

    def pick(idx, name, with_thumb=False):
        out = Path(IMAGES_DIR) / name
        thumb = Path(IMAGES_DIR) / "thumbs" / name if with_thumb else None
        subject = f"{title} {category} {slug.replace('-', ' ')} scene {idx}"
        source = reserve_image(subject, idx, out, thumb, used, topic=title)
        created.append(out)
        if thumb is not None:
            created.append(thumb)
        print(f"  [img {idx + 1}/6] {name} <- reserve ({source})")
        return name

    try:
        cover_name = pick(0, f"{slug}-cover-{ts}.webp", with_thumb=True)
        content_names = [(i, pick(i, f"{slug}-img{i}-{ts}.webp")) for i in range(1, 6)]
    except ReserveShortage as exc:
        for path in created:  # leave the article untouched, no half-done state
            path.unlink(missing_ok=True)
        print(f"  WAIT article — {exc} (subject listed in reserve/missing_subjects.json)")
        return False

    # === UPDATE JSON ===
    d['image'] = f"images/{cover_name}"

    # Rebuild inline content images (remove old figures, inject new)
    content = d.get('content', '')
    content = re.sub(r'<figure[^>]*>.*?</figure>', '', content, flags=re.DOTALL | re.IGNORECASE)

    new_fig_html = []
    for i, name in content_names:
        topic_words = title.replace("'", "").replace('"', '')[:80]
        alt = f"{topic_words} - educational activity illustration {i}"
        new_fig_html.append(
            f'\n<figure class="article-image my-8">\n'
            f'  <img src="../images/{name}" alt="{alt}" loading="lazy" width="1200" height="675" class="w-full rounded-xl shadow-md">\n'
            f'</figure>\n'
        )

    # Inject after H2 tags evenly
    h2_matches = list(re.finditer(r'</h2>', content, re.IGNORECASE))
    if len(h2_matches) >= len(new_fig_html) and new_fig_html:
        step = max(1, len(h2_matches) // len(new_fig_html))
        positions = [h2_matches[min(i * step, len(h2_matches) - 1)].end() for i in range(len(new_fig_html))]
        for pos, html in sorted(zip(positions, new_fig_html), reverse=True):
            content = content[:pos] + html + content[pos:]
    else:
        content += '\n'.join(new_fig_html)

    d['content'] = content

    with open(pf, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=2, ensure_ascii=False)

    print(f"  SAVED (6/6 images from the reserve): {os.path.basename(pf)}")
    return True


def main():
    posts = sorted(glob.glob(os.path.join(POSTS_DIR, '*.json')))
    print(f"\nReplace images for {len(posts)} articles from the Artistly reserve (no network)\n")

    done = 0
    for i, pf in enumerate(posts, 1):
        print(f"\n[{i}/{len(posts)}]", end='')
        if regenerate_article_images(pf):
            done += 1

    print(f"\n{'=' * 65}")
    print(f"{done}/{len(posts)} articles updated; {len(posts) - done} wait for the reserve.")
    print("Now run: python scripts/build_articles.py")


if __name__ == "__main__":
    main()
