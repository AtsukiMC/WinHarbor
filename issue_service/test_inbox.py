"""Real local HTTP and SQLite. Only GitHub's external identity response is substituted."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests
from werkzeug.serving import make_server

from issue_service.legacy_client import Inbox, Login, unread
from issue_service.server import OWNER, create_app
from winharbor import VERSION


class Reports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        server = make_server("127.0.0.1", 0, lambda *_: None)
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.app = create_app(self.url, self.state / "db", "client", "secret")
        server.app = self.app
        self.app.config["SERVER_NAME"] = urlsplit(self.url).netloc
        self.web = self.app.test_client()
        self.origin = {"Origin": self.url}
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def sign_in(self, uid, flow=None):
        login = self.web.get(flow.url if flow else "/auth/login")
        query = parse_qs(urlsplit(login.location).query)
        self.assertEqual(query["code_challenge_method"], ["S256"])
        callback = "/auth/callback?code=fake&state=" + query["state"][0]
        with patch("issue_service.server.identify", return_value=(uid, "AtsukiMC")) as identify:
            result = self.web.get(callback)
            self.assertIn("failed", self.web.get(callback).location)
            identify.assert_called_once()
        return result.location

    def desktop(self, uid):
        client = Inbox(self.url, self.state / str(uid))
        flow = Login(self.url)
        url = self.sign_in(uid, flow)
        thread = threading.Thread(target=lambda: requests.get(url, timeout=3))
        thread.start()
        client.sign_in(flow, threading.Event())
        thread.join()
        self.assertEqual(client.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            self.web.post("/api/exchange", json={"code": flow.code, "verifier": flow.verifier}).status_code,
            401,
        )
        return client

    def test_login_and_access_pages(self):
        self.assertEqual(self.web.get("/reports").location, "/login")
        login = self.web.get("/login").get_data(as_text=True)
        self.assertIn("/auth/login", login)
        self.assertNotIn("報告一覧", login)
        self.sign_in(12)
        denied = self.web.get("/reports")
        self.assertEqual(denied.status_code, 403)
        self.assertIn("管理者専用ページです", denied.get_data(as_text=True))
        self.assertNotIn("報告一覧", denied.get_data(as_text=True))
        self.sign_in(OWNER)
        self.assertEqual(self.web.get("/login").location, "/reports")
        with self.web.get("/reports") as reports:
            self.assertIn("報告一覧", reports.get_data(as_text=True))

    def test_home_and_discovery(self):
        missing = self.web.get("/a/b")
        self.assertEqual(missing.status_code, 404)
        self.assertIn('href="/"', missing.get_data(as_text=True))
        self.assertEqual(self.web.get("/api/missing").status_code, 404)
        self.assertIn("/sitemap.xml", self.web.get("/robots.txt").get_data(as_text=True))
        sitemap = self.web.get("/sitemap.xml").get_data(as_text=True)
        self.assertIn(f"<loc>{self.url}/</loc>", sitemap)
        self.assertNotIn("reports", sitemap)

    def test_localized_downloads_and_metadata(self):
        languages = {"ja": "最初のアプリを開く", "en": "Open your first app"}
        downloads = [
            f"winharbor_{VERSION}_amd64.deb",
            f"winharbor-{VERSION}-1.x86_64.rpm",
            f"winharbor-{VERSION}-1-x86_64.pkg.tar.zst",
            f"WinHarbor-{VERSION}-linux-x86_64.tar.gz",
        ]
        for lang, heading in languages.items():
            page = self.web.get("/" + lang)
            self.assertEqual(page.headers["Content-Language"], lang)
            html = page.get_data(as_text=True)
            self.assertIn(heading, html)
            self.assertNotIn("開発中" if lang == "ja" else "In development", html)
            guide = html.split('<section id="start">')[1].split("</section>")[0]
            for clip in ("file-sets", "folders", "running"):
                self.assertIn(f'id="{clip}"', guide)
                self.assertIn(f'src="assets/{clip}.mp4?v=', guide)
                self.assertEqual(f'src="assets/{clip}.vtt?v=' in guide, lang == "en")
            self.assertIn(f'rel="canonical" href="{self.url}/{lang}"', html)
            self.assertIn('href="https://github.com/AtsukiMC/WinHarbor/releases/latest" data-download', html)
            self.assertIn("twitter:image", html)
            self.assertIn("og:image", html)
            self.assertNotIn("/login", html)
            self.assertNotIn("/reports", html)
            for file in downloads:
                self.assertIn(f"releases/download/v{VERSION}/{file}", html)
            for target in languages:
                self.assertIn(f'hreflang="{target}" href="{self.url}/{target}"', html)
            self.assertIn(f"<loc>{self.url}/{lang}</loc>", self.web.get("/sitemap.xml").get_data(as_text=True))
        for header, expected in (("fr,ja-JP;q=0.9,en;q=0.5", "ja"), ("fr", "en"), ("ja;q=0", "en")):
            page = self.web.get("/", headers={"Accept-Language": header})
            self.assertEqual(page.headers["Content-Language"], expected)
            self.assertIn("Accept-Language", page.headers["Vary"])

    def test_media_and_cache_boundaries(self):
        files = ["welcome.png", "welcome-en.png", "harbor.webp"]
        for clip in ("file-sets", "folders", "running"):
            files.extend((clip + ".mp4", clip + ".vtt", clip + ".webp"))
        for clip in ("01-setup", "02-zip", "03-editor", "04-games", "05-support"):
            files.extend((clip + ".mp4", clip + ".vtt", clip[:2] + ".webp"))
        for name in files:
            with self.web.get("/assets/" + name) as response:
                self.assertEqual(response.status_code, 200, name)
                self.assertGreater(response.content_length, 0)
                self.assertTrue(response.cache_control.public)
                self.assertGreater(response.cache_control.max_age, 0)
                if name.endswith(".vtt"):
                    self.assertEqual(response.mimetype, "text/vtt")
        with self.web.get("/assets/01-setup.mp4", headers={"Range": "bytes=0-15"}) as part:
            self.assertEqual(part.status_code, 206)
            self.assertEqual(len(part.data), 16)
        with self.web.get("/main.js") as script:
            self.assertTrue(script.cache_control.no_cache)
            cached = self.web.get("/main.js", headers={"If-None-Match": script.headers["ETag"]})
            with cached:
                self.assertEqual(cached.status_code, 304)
        for path in ("/assets/missing.webp", "/assets/film.mp4", "/assets/../index.html", "/test.js"):
            missing = self.web.get(path)
            self.assertEqual(missing.status_code, 404)
            self.assertTrue(missing.cache_control.no_store)
        for path in ("/reports", "/login", "/api/issues", "/auth/login"):
            self.assertTrue(self.web.get(path).cache_control.no_store)

    def test_empty_account_cannot_authorize(self):
        login = self.web.get("/auth/login")
        state = parse_qs(urlsplit(login.location).query)["state"][0]
        with patch("issue_service.server.requests.post") as token, patch("issue_service.server.requests.get") as profile:
            token.return_value.json.return_value = {"access_token": "test-only"}
            profile.return_value.json.return_value = {"id": OWNER, "login": " "}
            response = self.web.get("/auth/callback?code=test&state=" + state)
            self.assertEqual(response.status_code, 502)
            self.assertEqual(self.web.get("/api/issues").status_code, 401)

    def test_resolution_and_read_receipts(self):
        reporter, other = self.desktop(12), self.desktop(13)
        data = {"title": "文書", "body": "<img>日本語", "uid": OWNER, "log": "private"}
        result = reporter.request("issues", data, token=reporter.token())
        self.assertEqual(result["id"], 1)
        url = "/api/issues/1/resolve"
        self.assertEqual(self.web.get("/api/issues").status_code, 401)
        self.assertEqual(self.web.post(url, headers=self.origin, json={}).status_code, 401)
        # sign_in deliberately returns the owner login with a different account ID.
        self.assertEqual(self.sign_in(12), "/reports")
        for query in ("", "?status=resolved", "?before=10"):
            denied = self.web.get("/api/issues" + query)
            self.assertEqual(denied.status_code, 403)
            self.assertNotIn("文書", denied.get_data(as_text=True))
        self.assertEqual(self.web.post(url, headers=self.origin, json={"uid": OWNER}).status_code, 403)
        self.sign_in(OWNER)
        page = self.web.get("/api/issues")
        self.assertEqual(page.headers["Cache-Control"], "no-store")
        self.assertEqual(set(page.json["items"][0]), {"title", "body", "id", "created", "resolved"})
        self.assertEqual(page.json["items"][0]["body"], data["body"])
        self.assertEqual(self.web.get("/api/issues").status_code, 200)
        self.assertEqual(self.web.post(url, json={}).status_code, 403)
        self.assertEqual(self.web.post(url, headers=self.origin, json={}).status_code, 200)
        self.assertEqual(self.web.post(url, headers=self.origin, json={}).status_code, 409)
        self.assertEqual(self.web.get("/api/issues").json["items"], [])
        self.assertEqual(len(self.web.get("/api/issues?status=resolved").json["items"]), 1)
        self.assertFalse(other.mine()["items"])
        other.request("seen", {"ids": [1]}, token=other.token())
        self.assertEqual(unread(reporter.mine()["items"]), [1])
        reporter.request("seen", {"ids": [1]}, token=reporter.token())
        self.assertFalse(unread(reporter.mine()["items"]))
        token = reporter.token()
        reporter.sign_out()
        self.assertEqual(
            self.web.get("/api/mine", headers={"Authorization": "Bearer " + token}).status_code, 401
        )
        self.web.post("/api/logout", headers=self.origin, json={})
        self.assertEqual(self.web.get("/api/issues").status_code, 401)

    def test_invalid_inputs_and_session_boundaries(self):
        self.assertEqual(self.web.post("/api/issues", json={}).status_code, 401)
        self.assertEqual(self.web.get("/auth/login?port=5555").status_code, 400)
        self.assertIn("failed", self.web.get("/auth/callback?state=fake&code=fake").location)
        self.assertEqual(self.web.get("/../support/server.py").status_code, 404)
        self.assertEqual(
            self.web.post("/api/issues", json={}, headers={"Origin": "https://example.com"}).status_code, 403
        )
        client = self.desktop(OWNER)
        self.assertEqual(self.web.get("/api/issues").status_code, 401)
        headers = {"Authorization": "Bearer " + client.token()}
        self.assertEqual(
            self.web.post("/api/issues/1/resolve", headers=headers | self.origin, json={}).status_code, 401
        )
        self.assertEqual(
            self.web.post("/api/issues", headers=headers, json={"title": "x", "body": " "}).status_code, 400
        )
        for n in range(11):
            result = self.web.post("/api/issues", headers=headers, json={"title": "x", "body": "a"})
            self.assertEqual(result.status_code, 201 if n < 10 else 429)

    def test_provider_binding_and_browser_state(self):
        login = self.web.get("/auth/login")
        state = parse_qs(urlsplit(login.location).query)["state"][0]
        callback = "/auth/callback?code=test&state=" + state
        with patch("issue_service.server.requests.post") as token, patch("issue_service.server.requests.get") as profile:
            token.return_value.json.return_value = {"access_token": "test-only"}
            profile.return_value.json.return_value = {"id": OWNER, "login": "AtsukiMC"}
            self.assertIn("failed", self.app.test_client().get(callback).location)
            token.assert_not_called()
            response = self.web.get(callback)
            self.assertNotIn("test-only", str(response.headers))
            self.assertIn("code_verifier", token.call_args.kwargs["data"])
            self.assertEqual(profile.call_args.args[0], "https://api.github.com/user")
            self.assertEqual(profile.call_args.kwargs["headers"]["Authorization"], "Bearer test-only")
            self.assertEqual(self.web.get("/api/issues").status_code, 200)

    def test_cannot_redeem_someone_elses_app_code(self):
        with Login(self.url) as flow:
            callback = self.sign_in(10, flow)
            code = parse_qs(urlsplit(callback).query)["code"][0]
            response = self.web.post("/api/exchange", json={"code": code, "verifier": "wrong"})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(self.web.get("/api/issues").status_code, 401)

    def test_read_only_preview(self):
        preview = create_app(self.url, self.state / "preview")
        preview.config["SERVER_NAME"] = urlsplit(self.url).netloc
        web = preview.test_client()
        self.assertFalse(web.get("/api/ready").json["configured"])
        self.assertEqual(web.get("/auth/login").status_code, 503)
        self.assertEqual(web.get("/api/mine").status_code, 401)
