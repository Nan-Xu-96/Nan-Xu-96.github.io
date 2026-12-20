"""Exercise the author workflow without touching the real blog or the network."""

from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from article_files import load_posts


class BlogTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="blog-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        (self.root / "articles").mkdir()
        shutil.copytree(ROOT / "scripts", self.root / "scripts")
        shutil.copytree(ROOT / "static", self.root / "static")
        shutil.copyfile(ROOT / "site.json", self.root / "site.json")

    def note(self, filename, text):
        target = self.root / "articles" / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def build(self):
        subprocess.run([sys.executable, "-B", str(self.root / "scripts/build.py")],
                       cwd=self.root, check=True, capture_output=True, text=True)
        return self.root / "_site"

    def test_plain_markdown_needs_no_index(self):
        self.note("2026-12-20-我的笔记.md", "# 中文标题\n\n这是一段**加粗**摘要。\n")
        post, = load_posts(self.root)
        self.assertEqual(post["title"], "中文标题")
        self.assertEqual(post["date"], "2026-12-20")
        self.assertEqual(post["slug"], "我的笔记")
        self.assertEqual(post["category"], "未分类")
        self.assertEqual(post["summary"], "这是一段加粗摘要。")
        site = self.build()
        self.assertTrue((site / "posts/我的笔记.html").is_file())
        self.assertIn("%E6%88%91%E7%9A%84%E7%AC%94%E8%AE%B0.html", (site / "index.html").read_text())
        self.assertFalse((self.root / "articles/index.json").exists())

    def test_front_matter_and_relative_links_and_images(self):
        self.note("另一篇.md", "---\ntitle: '标题：带冒号'\ndate: 2026-12-19\nslug: other-post\ncategory: 阅读\nsummary: 自定义摘要\n---\n正文。\n")
        self.note("子目录/2026-12-20-随笔.md", "# 随笔\n\n[另一篇](../另一篇.md#section)\n\n![图](图片%20一.svg)\n")
        self.note("子目录/图片 一.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
        site = self.build()
        page = (site / "posts/随笔.html").read_text()
        self.assertIn('href="other-post.html#section"', page)
        self.assertIn('src="../media/%E5%AD%90%E7%9B%AE%E5%BD%95/%E5%9B%BE%E7%89%87%20%E4%B8%80.svg"', page)
        self.assertTrue((site / "media/子目录/图片 一.svg").is_file())
        self.assertIn("标题：带冒号", (site / "posts/other-post.html").read_text())

    def test_draft_deletion_and_slug_change_remove_old_pages(self):
        path = self.note("note.md", "---\ndate: 2026-12-20\nslug: old-slug\n---\n正文\n")
        site = self.build()
        self.assertTrue((site / "posts/old-slug.html").exists())
        path.write_text("---\ndate: 2026-12-20\nslug: new-slug\n---\n正文\n")
        self.build()
        self.assertFalse((site / "posts/old-slug.html").exists())
        self.assertTrue((site / "posts/new-slug.html").exists())
        path.write_text("---\ndraft: true\n---\n私密草稿\n")
        self.build()
        self.assertFalse((site / "posts/new-slug.html").exists())
        self.assertNotIn("私密草稿", (site / "archive.html").read_text())
        path.unlink()
        self.build()
        self.assertEqual(load_posts(self.root), [])

    def test_bad_yaml_dates_and_unsafe_slugs_fail_with_filename(self):
        for text in ("---\ntitle: [broken\n---\ntext", "---\ndate: 2026-02-31\n---\ntext", "---\nslug: ../escape\n---\ntext"):
            with self.subTest(text=text):
                self.note("bad.md", text)
                with self.assertRaisesRegex(ValueError, r"bad\.md"):
                    load_posts(self.root)

    def test_duplicate_slugs_do_not_overwrite_articles(self):
        self.note("first.md", "---\nslug: same\ndate: 2026-12-20\n---\n第一篇")
        self.note("second.md", "---\nslug: SAME\ndate: 2026-12-20\n---\n第二篇")
        with self.assertRaisesRegex(ValueError, "重复"):
            load_posts(self.root)

    def test_default_date_comes_from_first_commit_not_checkout_time(self):
        self.note("note.md", "# 无日期笔记\n\n正文\n")
        commands = (["git", "init", "--quiet"], ["git", "add", "articles"],
                    ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--quiet", "-m", "Add note"])
        environment = dict(os.environ, GIT_AUTHOR_DATE="2026-01-02T12:00:00+08:00", GIT_COMMITTER_DATE="2026-01-02T12:00:00+08:00")
        for command in commands:
            subprocess.run(command, cwd=self.root, env=environment, check=True, capture_output=True)
        post, = load_posts(self.root)
        self.assertEqual(post["date"], "2026-01-02")

    def test_clean_build_is_reproducible(self):
        self.note("2026-12-20-note.md", "# Note\n\nHello.\n")
        site = self.build()
        before = {p.relative_to(site): p.read_bytes() for p in site.rglob("*") if p.is_file()}
        (site / "stale.html").write_text("old generated page")
        self.build()
        after = {p.relative_to(site): p.read_bytes() for p in site.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertTrue((site / ".nojekyll").is_file())
        self.assertTrue((site / "assets/style.css").is_file())

    def test_recent_articles_include_latest_in_date_order(self):
        for day in (18, 20, 19):
            self.note(f"2026-12-{day}-note-{day}.md", f"# Note {day}\n\n正文。\n")
        site = self.build()
        page = (site / "index.html").read_text()
        recent = page.split('<section aria-labelledby="recent">', 1)[1].split('</section>', 1)[0]
        positions = [recent.index(f'posts/note-{day}.html') for day in (20, 19, 18)]
        self.assertEqual(positions, sorted(positions))
        # A newly pushed article must enter the list even though it is also the lead.
        self.note("2026-12-21-new-note.md", "# New note\n\n新文章正文。\n")
        self.build()
        updated = (site / "index.html").read_text()
        recent = updated.split('<section aria-labelledby="recent">', 1)[1].split('</section>', 1)[0]
        self.assertLess(recent.index('posts/new-note.html'), recent.index('posts/note-20.html'))


if __name__ == "__main__":
    unittest.main()
