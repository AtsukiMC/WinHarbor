"""Desktop-only issue session. GitHub credentials stay out of the app and Wine."""

import hashlib
import http.client
import json
import os
import secrets
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from .common import Problem

# Set at packaging time. Never guess a public domain for a report.
DEFAULT_ORIGIN = ""


class SignedOut(Problem):
    pass


class Callback(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # Never record a one-time code.

    def do_GET(self):
        url = urlsplit(self.path)
        code = parse_qs(url.query).get("code", [""])[0]
        if (
            url.path != "/finish"
            or not code
            or len(code) > 80
            or self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
        ):
            self.send_error(400)
            return
        self.server.code = code
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        self.wfile.write("WinHarbor に戻ってログイン結果を確認してください。".encode())


class Login(HTTPServer):
    timeout = 0.5
    code = None

    def __init__(self, origin):
        super().__init__(("127.0.0.1", 0), Callback)
        self.verifier = secrets.token_urlsafe(32)
        challenge = hashlib.sha256(self.verifier.encode()).hexdigest()
        self.url = origin + "/auth/login?" + urlencode({"port": self.server_port, "challenge": challenge})

    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(2)
        return sock, addr

    def wait(self, cancelled):
        with self:
            until = time.monotonic() + 180
            while not self.code:
                if cancelled.is_set():
                    return None
                if time.monotonic() >= until:
                    raise Problem("ログインの時間が切れました。もう一度お試しください。")
                self.handle_request()
        return {"code": self.code, "verifier": self.verifier}


class Inbox:
    def __init__(self, state):
        self.origin = os.getenv("WINHARBOR_REPORT_ORIGIN", DEFAULT_ORIGIN).rstrip("/")
        self.path = state / ("inbox-" + hashlib.sha256(self.origin.encode()).hexdigest()[:24])

    def token(self):
        try:
            return self.path.read_text()
        except FileNotFoundError:
            return ""

    def request(self, route, data=None, *, token=""):
        url = urlsplit(self.origin)
        if (
            not url.hostname
            or url.path
            or url.username
            or url.query
            or url.fragment
            or not (url.scheme == "https" or url.scheme == "http" and url.hostname == "127.0.0.1")
        ):
            raise Problem("報告先が設定されていません。")
        client = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = client(url.netloc, timeout=10)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            conn.request(
                "POST" if data is not None else "GET",
                "/api/" + route,
                None if data is None else json.dumps(data, ensure_ascii=False).encode(),
                headers,
            )
            response = conn.getresponse()
            if response.status == 401:
                raise SignedOut("もう一度 GitHub でログインしてください。")
            if response.status == 429:
                raise Problem("報告は 1 時間に 10 件までです。しばらくしてからお試しください。")
            if response.status not in (200, 201):
                raise Problem("報告先に接続できませんでした。しばらくしてからお試しください。")
            return json.loads(response.read(512_000))
        except (http.client.HTTPException, OSError, ValueError) as exc:
            raise Problem("通信に失敗しました。接続を確認してください。") from exc
        finally:
            conn.close()

    def sign_in(self, login, cancelled):
        data = login.wait(cancelled)
        if not data:
            return
        result = self.request("exchange", data)
        if cancelled.is_set():
            return
        with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as out:
            out.write(result["token"])
        os.replace(out.name, self.path)

    def sign_out(self):
        try:
            self.request("logout", {}, token=self.token())
        except SignedOut:
            pass
        self.path.unlink(missing_ok=True)

    def mine(self):
        token = self.token()
        if not token:
            return None
        try:
            return self.request("mine", token=token)
        except SignedOut:
            if token == self.token():
                self.path.unlink(missing_ok=True)
            return None


def unread(items):
    return [item["id"] for item in items if item["resolved"] and not item["seen"]]
