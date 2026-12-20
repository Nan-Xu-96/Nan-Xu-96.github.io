"""Offline contract tests: no Zhihu uploads, credentials or real publications."""

import base64
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from article_files import load_posts
from zhihu_format import Converter
from zhihu_state import GitHubStateStore, LocalStateStore, empty_state
from zhihu_sync import (PublishError, credentials, curl_publish, digest, load_bundle,
                        main, parse_response, prepare, publish, publish_request, selection, verify_run)


class MemoryStore:
    def __init__(self):
        self.saved = empty_state()
        self.writes = 0
        self.fail_at = None

    def read(self):
        return deepcopy(self.saved)

    def write(self, state):
        self.writes += 1
        if self.writes == self.fail_at:
            raise RuntimeError("state write failure")
        self.saved = deepcopy(state)


class ZhihuTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="zhihu-test-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "articles").mkdir()
        self.output = self.root / "preview"

    def note(self, body="这是用于验证同步流程的完整正文。", enabled=True, filename="note.md", extra=""):
        path = self.root / "articles" / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"---\ntitle: 测试文章\ndate: 2026-12-20\nzhihu: {str(enabled).lower()}\n{extra}---\n{body}\n", encoding="utf-8")
        return path

    def bundle(self):
        self.note()
        with patch("zhihu_sync.source_commit", return_value="a" * 40):
            results = prepare(self.root, self.output)
        return load_bundle(self.output / "note/bundle.json", results[0]["hash"])

    def render(self, body, uploader=None):
        self.note(body)
        posts = load_posts(self.root)
        converter = Converter(self.root, posts[0], posts, self.output, uploader)
        return converter, converter.render(posts[0]["body"])

    def test_opt_in_and_snapshot_integrity(self):
        path = self.note(enabled=False)
        with patch("zhihu_sync.source_commit", return_value="a" * 40):
            self.assertEqual(prepare(self.root, self.output), [])
            result = prepare(self.root, self.root / "explicit", "note")[0]
        self.assertFalse(result["enabled"])
        with self.assertRaisesRegex(ValueError, "未启用"):
            load_bundle(self.root / "explicit/note/bundle.json", result["hash"])
        path.unlink()
        bundle = self.bundle()
        file = self.output / "note/bundle.json"
        file.write_text(json.dumps(dict(bundle, html="<p>changed</p>")))
        with self.assertRaisesRegex(ValueError, "哈希"):
            load_bundle(file, bundle["preview_hash"])

    def test_stable_id_and_invalid_metadata(self):
        self.note(extra="slug: first\n")
        post = load_posts(self.root)[0]
        self.assertEqual(selection(self.root, post)[:2], (True, "first"))
        self.note(extra="slug: first\nzhihu:\n  enabled: true\n  id: permanent-id\n")
        post = load_posts(self.root)[0]
        self.assertEqual(selection(self.root, post)[:2], (True, "permanent-id"))
        self.note(extra="zhihu: yes-please\n")
        with self.assertRaises(ValueError):
            selection(self.root, load_posts(self.root)[0])

    def test_documented_html_math_tables_code_and_quotes(self):
        body = '# 一级\n\n## 二级\n\n正文**加粗***斜体* ~~删除~~。\n\n> 第一段引用\n>\n> 第二段引用\n\n```python\nprint("<script>")\n```\n\n$$ E=mc^2 $$\n\n| 表头 |\n| --- |\n| **保留文字** |\n'
        converter, (html, preview) = self.render(body)
        for fragment in ('<h2>一级</h2>', '<h3>二级</h3>', '<b>加粗</b>', '<i>斜体</i>', '<pre lang="python">', '&lt;script&gt;', '<td>保留文字</td>', '<br>', 'alt=" E=mc^2 "', 'tex=%20E%3Dmc%5E2%20'):
            self.assertIn(fragment, html)
        self.assertNotIn("<thead", html)
        self.assertNotIn("<s>", html)
        self.assertNotIn("<blockquote>\n<p>", html)
        self.assertEqual(html.count("<tbody>"), html.count("</tbody>"))
        self.assertIn('src="https://www.zhihu.com/equation?', preview)
        _, (html, _) = self.render('正文长度应该大于九个字。\n\n| 仅表头 |\n| --- |\n')
        self.assertEqual(html.count("<tbody>"), html.count("</tbody>"))
        self.assertTrue(converter.warnings)

    def test_reject_unsafe_html_urls_missing_images_and_empty_body(self):
        cases = ["安全正文至少超过九个字。\n<script>alert(1)</script>",
                 "安全正文至少超过九个字。[危险](javascript:alert(1))",
                 "安全正文至少超过九个字。![图](../outside.png)",
                 "安全正文至少超过九个字。![图](C:\\Users\\missing.png)",
                 "安全正文至少超过九个字。![[image.png]]", ""]
        for body in cases:
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.render(body)

    def test_images_require_real_sdk_result_and_preview_keeps_original(self):
        (self.root / "articles/pic.png").write_bytes(b"offline-image-fixture")
        body = "这是正文，图片也需要完整确认。\n\n![说明](pic.png)"
        converter, (html, preview) = self.render(body)
        self.assertEqual(converter.pending, ["pic.png"])
        response = SimpleNamespace(is_success=True,
            media_url=SimpleNamespace(primary="https://pic1.zhimg.com/original.png"),
            media_meta=SimpleNamespace(width=600, height=400),
            extra=SimpleNamespace(watermark_image_url=SimpleNamespace(primary="https://pic1.zhimg.com/watermark.png")))
        uploader = Mock()
        uploader.upload_image.return_value = response
        converter, (html, preview) = self.render(body, uploader)
        uploader.upload_image.assert_called_once()
        self.assertEqual(converter.pending, [])
        self.assertIn('data-original-src="https://pic1.zhimg.com/original.png"', html)
        self.assertIn('src="https://pic1.zhimg.com/watermark.png"', html)
        self.assertIn('src="media/', preview)
        self.assertNotIn('data-watermark="original"', html)
        self.assertTrue((self.output / "media").is_dir())

    def test_invalid_article_never_uploads_and_pending_bundle_cannot_publish(self):
        self.note("太短")
        uploader = Mock()
        with patch("zhihu_sync.source_commit", return_value="a" * 40), self.assertRaises(ValueError):
            prepare(self.root, self.output, uploader=uploader)
        uploader.upload_image.assert_not_called()
        self.note("正文至少要有九个字才能发布。\n![图](https://example.com/photo.png)")
        with patch("zhihu_sync.source_commit", return_value="a" * 40):
            result = prepare(self.root, self.root / "pending")[0]
        with self.assertRaisesRegex(ValueError, "未准备"):
            load_bundle(self.root / "pending/note/bundle.json", result["hash"])

    def test_success_duplicate_changed_and_account_mismatch(self):
        bundle = self.bundle()
        store, transport = MemoryStore(), Mock(return_value={"content_token": "123", "url": "https://zhuanlan.zhihu.com/p/123"})
        request = publish_request(bundle, "任何人都可以评论", "没有声明", False, "")
        with self.assertRaisesRegex(ValueError, "账号"):
            publish(bundle, "other", ("author", "secret"), store, request, transport)
        transport.assert_not_called()
        def send(*args):
            self.assertEqual(store.saved["articles"]["author:note"]["status"], "publishing")
            return {"content_token": "123", "url": "https://zhuanlan.zhihu.com/p/123"}
        transport.side_effect = send
        self.assertEqual(publish(bundle, "author", ("author", "secret"), store, request, transport)["status"], "published")
        self.assertEqual(publish(bundle, "author", ("author", "secret"), store, request, transport)["status"], "skipped")
        with self.assertRaisesRegex(ValueError, "暂无更新"):
            publish(dict(bundle, html="changed"), "author", ("author", "secret"), store, request, transport)
        with self.assertRaisesRegex(ValueError, "不同的知乎固定 id"):
            publish(dict(bundle, id="renamed"), "author", ("author", "secret"), store, request, transport)
        self.assertEqual(transport.call_count, 1)
        self.assertNotIn("secret", json.dumps(store.saved))

    def test_reservation_failure_unknown_and_final_write_failure_never_resend(self):
        bundle = self.bundle()
        for mode in ("reserve-fails", "timeout", "final-write-fails"):
            with self.subTest(mode=mode):
                store = MemoryStore()
                transport = Mock(return_value={"content_token": "123", "url": "https://zhuanlan.zhihu.com/p/123"})
                if mode == "reserve-fails":
                    store.fail_at = 1
                elif mode == "final-write-fails":
                    store.fail_at = 2
                else:
                    transport.side_effect = PublishError("timeout")
                with self.assertRaises(RuntimeError):
                    publish(bundle, "author", ("author", "secret"), store, {}, transport)
                if mode == "reserve-fails":
                    transport.assert_not_called()
                else:
                    with self.assertRaisesRegex(ValueError, "未解决"):
                        publish(bundle, "author", ("author", "secret"), store, {}, transport, retry_rejected=True)
                    self.assertEqual(transport.call_count, 1)

    def test_response_contract_and_explicit_rejected_retry(self):
        for code, response in [(200, {"status": 1}), (200, {"status": False}), (500, {"status": 0}), (200, {"status": 0, "data": {}})]:
            with self.subTest(code=code, response=response), self.assertRaises(PublishError):
                parse_response(code, response)
        bundle, store = self.bundle(), MemoryStore()
        transport = Mock(side_effect=PublishError("unauthorized", ambiguous=False))
        with self.assertRaises(PublishError):
            publish(bundle, "author", ("author", "secret"), store, {}, transport)
        with self.assertRaises(ValueError):
            publish(bundle, "author", ("author", "secret"), store, {}, transport)
        transport.side_effect = None
        transport.return_value = {"content_token": "123", "url": "https://zhuanlan.zhihu.com/p/123"}
        publish(bundle, "author", ("author", "secret"), store, {}, transport, retry_rejected=True)
        self.assertEqual(transport.call_count, 2)

    def test_credentials_not_mixed_and_private_local_state(self):
        path = self.root / "creds.json"
        pair = {"ZHIHU_OPENAPI_APP_KEY": "author", "ZHIHU_OPENAPI_APP_SECRET": "private-secret"}
        self.assertEqual(credentials(pair, path), ("author", "private-secret"))
        path.write_text(json.dumps(pair))
        path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "不完整"):
            credentials({"ZHIHU_OPENAPI_APP_KEY": "author"}, path)
        with self.assertRaisesRegex(ValueError, "冲突"):
            credentials(dict(pair, ZHIHU_OPENAPI_APP_SECRET="other"), path)
        store = LocalStateStore(self.root / "state/state.json")
        store.write(empty_state())
        self.assertEqual(store.read(), empty_state())
        self.assertEqual(store.path.stat().st_mode & 0o777, 0o600)

    def test_curl_sends_saved_json_and_auth_only_in_stdin(self):
        def curl(argv, **kwargs):
            self.assertNotIn("private-secret", " ".join(argv))
            self.assertNotIn("author", " ".join(argv))
            self.assertNotIn("--retry", argv)
            self.assertNotIn("--location", argv)
            self.assertIn('header = "X-Extra-Info;"', kwargs["input"])
            request_line = next(l for l in kwargs["input"].splitlines() if l.startswith("data-binary"))
            request_path = Path(json.loads(request_line.split(" = ", 1)[1])[1:])
            self.assertEqual(json.loads(request_path.read_text()), {"type": "article"})
            response = {"status": 0, "data": {"type": "article", "content_token": "123", "url": "https://zhuanlan.zhihu.com/p/123"}}
            Path(argv[argv.index("--output") + 1]).write_text(json.dumps(response))
            return SimpleNamespace(returncode=0, stdout="200")
        with patch("zhihu_sync.subprocess.run", side_effect=curl):
            self.assertEqual(curl_publish({"type": "article"}, "author", "private-secret", "log-1")["content_token"], "123")

    def test_github_state_cas_conflict_does_not_overwrite(self):
        client = GitHubStateStore("owner/repo", "do-not-log-this")
        document = {"encoding": "base64", "sha": "old-sha", "content": base64.b64encode(json.dumps(empty_state()).encode()).decode()}
        api = Mock(side_effect=[document, RuntimeError("CAS conflict")])
        client.api = api
        state = client.read()
        with self.assertRaisesRegex(RuntimeError, "CAS"):
            client.write(state)
        self.assertEqual(api.call_args.args[2]["sha"], "old-sha")
        with self.assertRaisesRegex(RuntimeError, "先成功读取"):
            client.write(state)
        self.assertEqual(api.call_count, 2)
        client.api = Mock(side_effect=[None, {"ref": "existing"}])
        with self.assertRaisesRegex(RuntimeError, "拒绝自动重置"):
            client.read()
        self.assertTrue(all(call.args[0] == "GET" for call in client.api.call_args_list))

    def test_preview_run_requires_own_successful_main_run(self):
        run = {"workflow_id": 7, "head_branch": "main", "event": "push", "status": "completed", "conclusion": "success", "head_repository": {"full_name": "owner/repo"}, "head_sha": "a" * 40}
        workflow = {"path": ".github/workflows/pages.yml"}
        artifacts = {"artifacts": [{"name": "zhihu-previews", "expired": False, "id": 42}]}
        with patch("zhihu_sync.GitHubStateStore.api", side_effect=[run, workflow, artifacts]):
            self.assertEqual(verify_run("owner/repo", "token", 123), ("a" * 40, 42))
        for changed in ({"event": "pull_request"}, {"head_branch": "branch"}, {"conclusion": "failure"}, {"head_repository": {"full_name": "fork/repo"}}):
            with self.subTest(changed=changed), patch("zhihu_sync.GitHubStateStore.api", side_effect=[dict(run, **changed), workflow]), self.assertRaises(ValueError):
                verify_run("owner/repo", "token", 123)

    def test_cli_requires_confirmation_exact_snapshot_and_current_opt_in(self):
        bundle = self.bundle()
        arguments = ["zhihu_sync.py", "--root", str(self.root), "publish", "--queue", str(self.output),
                     "--slug", "note", "--preview-hash", bundle["preview_hash"],
                     "--source-commit", "a" * 40, "--account", "author",
                     "--local-state", str(self.root / "state.json")]
        with patch.dict(os.environ, {"ZHIHU_CONFIRM": "false"}, clear=True), patch("sys.argv", arguments), patch("zhihu_sync.publish") as send:
            with self.assertRaisesRegex(ValueError, "确认发布"):
                main()
            send.assert_not_called()
        wrong_source = list(arguments) + ["--confirm", "--source-commit", "b" * 40]
        with patch.dict(os.environ, {}, clear=True), patch("sys.argv", wrong_source), patch("zhihu_sync.publish") as send:
            with self.assertRaisesRegex(ValueError, "来源提交"):
                main()
            send.assert_not_called()
        with patch.dict(os.environ, {}, clear=True), patch("sys.argv", arguments + ["--confirm"]), patch("zhihu_sync.credentials", return_value=("author", "secret")), patch("zhihu_sync.publish", return_value={"status": "published", "url": "https://zhuanlan.zhihu.com/p/123"}) as send, patch("builtins.print"):
            main()
            self.assertEqual(send.call_args.args[0]["html"], bundle["html"])
            self.assertTrue(send.call_args.args[4]["confirmed"])
        self.note("正文现在已经修改，必须重新生成预览。")
        with patch.dict(os.environ, {}, clear=True), patch("sys.argv", arguments + ["--confirm"]), patch("zhihu_sync.publish") as send:
            with self.assertRaisesRegex(ValueError, "已修改"):
                main()
            send.assert_not_called()

    def test_publish_settings_topic_validation_and_safe_format_degradation(self):
        bundle = self.bundle()
        request = publish_request(bundle, "不允许评论", "包含 AI 辅助创作，作者对内容负责", True,
                                  "https://www.zhihu.com/topic/19555547/hot https://www.zhihu.com/topic/19555547/hot")
        self.assertEqual(request["content"]["comment_permission"], "nobody")
        self.assertEqual(request["content"]["creation_statement"], "ai_creation")
        self.assertTrue(request["content"]["table_of_contents_enabled"])
        self.assertEqual(len(request["content"]["topics"]), 1)
        with self.assertRaises(ValueError):
            publish_request(bundle, "all", "没有声明", False, "")
        with self.assertRaises(ValueError):
            publish_request(bundle, "任何人都可以评论", "没有声明", False, "https://evil.example/topic/123")
        converter, (html, _) = self.render("这是完整正文，<mark>重点文字</mark>和<u>下划线</u>都要保留。")
        self.assertIn("重点文字", html)
        self.assertIn("下划线", html)
        self.assertNotIn("<mark", html)
        self.assertTrue(converter.warnings)


if __name__ == "__main__":
    unittest.main()
