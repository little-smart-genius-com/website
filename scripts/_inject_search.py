"""Blog pages: make sure the search index is NOT embedded inline (SEO A3, 2026-12-07).

Before: this step ("Inject search index" of autoblog.yml) copied search_index.json (~900 KB) into every
blog listing page as window.__SEARCH_INDEX__ (194 pages of ~842 KB each). blog-search.js now fetches
/search_index.json on demand (first interaction with the search toolbar), so this step only removes a
leftover inline index from blog/*.html (and the legacy blog.html / blog-N.html at the root, if any).
Files are rewritten only when they change; bytes and line endings are otherwise kept.
"""
import glob
import os
import re

# Resolve project root (parent of scripts/)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)

INLINE = re.compile(rb'[ \t]*<script>window\.__SEARCH_INDEX__=.*?;</script>[ \t]*\r?\n?', re.DOTALL)

blog_files = sorted(glob.glob(os.path.join(PROJECT_ROOT, 'blog', '*.html')))
blog_files += [os.path.join(PROJECT_ROOT, 'blog.html')] + sorted(glob.glob(os.path.join(PROJECT_ROOT, 'blog-[0-9]*.html')))
cleaned = 0
for blog_file in blog_files:
    if not os.path.exists(blog_file):
        continue
    with open(blog_file, 'rb') as f:
        content = f.read()
    new = INLINE.sub(b'', content)
    if new != content:
        with open(blog_file, 'wb') as f:
            f.write(new)
        cleaned += 1
        print(f'[OK] {os.path.relpath(blog_file, PROJECT_ROOT)}: inline search index removed')

print(f'\nInline search index removed from {cleaned} page(s); blog-search.js loads /search_index.json on demand.')
