"""
Fix/regenerate images for articles from the pre-generated Artistly reserve (reserve/).

No image API and no placeholder: the reserve (scripts/image_reserve.py) is the only source.
If the reserve has nothing for an article, its image is left as it is and the subject is added to
reserve/missing_subjects.json for a human Artistly session.
Supports CLI arguments for use from GitHub Actions.
"""
import os
import sys
import json
import re
import argparse
import time
from pathlib import Path

# Cross-platform: works both locally and on GitHub Actions
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from image_reserve import reserve_image, ReserveShortage  # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')

# ── Directories ──
DATA_DIR = "data"
ARCHIVE_DIR = os.path.join(DATA_DIR, "archive_posts")
POSTS_DIR = "posts"
IMAGES_DIR = "images"


def find_post_file(slug):
    for search_dir in [POSTS_DIR, ARCHIVE_DIR, DATA_DIR]:
        if not os.path.isdir(search_dir):
            continue
        for f in os.listdir(search_dir):
            if f.endswith('.json') and slug in f:
                return os.path.join(search_dir, f)
    return None


def place_image(subject, idx, filename, topic, used, with_thumb=False):
    """Compose the reserve image into images/<filename>. Returns the relative path or None (shortage)."""
    out = Path(IMAGES_DIR) / filename
    thumb = Path(IMAGES_DIR) / "thumbs" / filename if with_thumb else None
    try:
        source = reserve_image(subject, idx, out, thumb, used, topic=topic)
    except ReserveShortage as exc:
        print(f"  ⏳ {exc} -- image left unchanged, subject listed in reserve/missing_subjects.json")
        return None
    print(f"  ✅ {filename} from reserve ({source}, {out.stat().st_size // 1024}KB)")
    return f"images/{filename}"


def process_article(post_path, force=False, image_type=None):
    print(f"\n{'='*60}")
    print(f"📄 Processing: {os.path.basename(post_path)}")

    with open(post_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    slug = data.get('slug', os.path.basename(post_path).rsplit('-', 1)[0])
    content = data.get('content', '')
    title = data.get('title', slug.replace('-', ' '))
    timestamp = str(int(time.time()))
    changed = False
    used = set()

    cover_concept = data.get('cover_concept', f'Educational illustration about {title}')

    images_in_content = []
    simple_img_pattern = re.compile(r"<img[^>]+src=['\"]([^'\"]+)['\"][^>]+alt=['\"]([^'\"]*)['\"]", re.IGNORECASE)
    for m in simple_img_pattern.finditer(content):
        pre_text = content[:m.start()]
        h2_match = list(re.finditer(r"<h2[^>]*>(.*?)</h2>", pre_text, re.IGNORECASE))
        concept = h2_match[-1].group(1) if h2_match else f"Educational activity for {title}"
        images_in_content.append((m.group(1), m.group(2), concept))

    # Cover
    if image_type is None or image_type == 'cover':
        current_cover = data.get('image', '')
        needs_cover = force or 'placehold.co' in current_cover or not current_cover
        if needs_cover:
            print("  🖼️ Replacing COVER from the reserve...")
            existing_cover = os.path.basename(current_cover) if current_cover else ''
            cover_filename = (existing_cover if existing_cover.endswith('.webp') and 'placehold' not in existing_cover
                              else f"{slug}-cover-{timestamp}.webp")
            cover_path = place_image(f"{title} {cover_concept}", 0, cover_filename, title, used, with_thumb=True)
            if cover_path:
                data['image'] = cover_path
                changed = True

    # Content images
    idx = 1
    for src, alt, concept in images_in_content:
        is_target = False
        if image_type is None:
            is_target = force or 'placehold.co' in src
        elif image_type == f'img{idx}':
            is_target = True

        if is_target:
            print(f"  🖼️ Replacing img{idx} (context: {concept[:40]}...) from the reserve...")
            existing_basename = os.path.basename(src).split('?')[0]  # strip cache busters
            if existing_basename.endswith('.webp') and 'placehold' not in src:
                filename = existing_basename
            else:
                filename = f"{slug}-img{idx}-{timestamp}.webp"
            img_path = place_image(f"{concept} {alt} {title}", idx, filename, title, used)
            if img_path:
                # Only update the content reference if the filename actually changed
                if filename != existing_basename:
                    content = content.replace(src, f"../images/{filename}")
                changed = True
        idx += 1

    if changed:
        data['content'] = content
        with open(post_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        print(f"  💾 Saved changes to {post_path}")
    else:
        print("  ℹ️ No changes needed")

    return changed


def main_run(args):
    os.makedirs(IMAGES_DIR, exist_ok=True)
    if args.slug:
        post_path = find_post_file(args.slug)
        if not post_path:
            print(f"❌ No JSON found for slug: {args.slug}")
            sys.exit(1)
        process_article(post_path, force=args.force, image_type=args.image_type)
    else:
        print("🔍 Scanning all articles for placeholder images...")
        all_posts = []
        for search_dir in [POSTS_DIR, ARCHIVE_DIR]:
            if os.path.isdir(search_dir):
                for f in os.listdir(search_dir):
                    if f.endswith('.json'):
                        all_posts.append(os.path.join(search_dir, f))

        processed = 0
        for post_path in sorted(all_posts):
            try:
                with open(post_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                has_placeholder = 'placehold.co' in data.get('image', '') or 'placehold.co' in data.get('content', '')
                if has_placeholder or args.force:
                    if process_article(post_path, force=args.force, image_type=args.image_type):
                        processed += 1
            except Exception as e:
                print(f"  ❌ Error processing {post_path}: {e}")

        print(f"\n{'='*60}")
        print(f"✅ Done! Processed {processed} articles.")


def main():
    parser = argparse.ArgumentParser(description='Fix/replace article images from the Artistly reserve')
    parser.add_argument('--slug', type=str, default='', help='Target article slug')
    parser.add_argument('--force', action='store_true', help='Replace all images, not only placeholders')
    parser.add_argument('--image-type', type=str, default=None, help='Specific image type (cover, img1, img2...)')
    args = parser.parse_args()
    main_run(args)


if __name__ == "__main__":
    main()
