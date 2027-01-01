"""Same-origin website and issue inbox. GitHub credentials never leave this service."""

import base64
import hashlib
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import requests
from flask import (
    Flask,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
)

from winharbor import VERSION, compatibility

OWNER = 234357904  # GitHub numeric account ID, not a mutable login or a client claim.
SITE = Path(__file__).resolve().parents[1] / "website"
GUIDES = ("run-exe", "open-with", "file-sets")
SESSION = "wh_session"
SCHEMA = """
CREATE TABLE IF NOT EXISTS logins (
 state TEXT PRIMARY KEY, browser TEXT, verifier TEXT, port INTEGER, challenge TEXT, expires INTEGER
);
CREATE TABLE IF NOT EXISTS grants (
 code TEXT PRIMARY KEY, challenge TEXT, uid INTEGER, login TEXT, expires INTEGER
);
CREATE TABLE IF NOT EXISTS sessions (
 digest TEXT PRIMARY KEY, kind TEXT, uid INTEGER, login TEXT, expires INTEGER
);
CREATE TABLE IF NOT EXISTS reports (
 id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
 created INTEGER NOT NULL, resolved INTEGER, seen INTEGER
);
CREATE INDEX IF NOT EXISTS by_user ON reports(uid, created);
CREATE INDEX IF NOT EXISTS by_status ON reports(resolved,id);
"""


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def identify(client, secret, callback, code, verifier):
    """Request public identity only. Do not retain a GitHub access token."""
    params = {
        "client_id": client,
        "client_secret": secret,
        "code": code,
        "redirect_uri": callback,
        "code_verifier": verifier,
    }
    try:
        reply = requests.post(
            "https://github.com/login/oauth/access_token",
            data=params,
            headers={"Accept": "application/json"},
            timeout=10,
            allow_redirects=False,
        )
        reply.raise_for_status()
        token = reply.json()["access_token"]
        user = requests.get(
            "https://api.github.com/user",
            headers={"Authorization": "Bearer " + token},
            timeout=10,
            allow_redirects=False,
        )
        user.raise_for_status()
        data = user.json()
        uid, login = data["id"], data["login"]
        if type(uid) is not int or not 0 < uid < 2**63 or not isinstance(login, str) or not login.strip():
            abort(502, "GitHub returned an invalid account.")
        return uid, login
    except (requests.RequestException, ValueError, KeyError, TypeError):
        abort(502, "GitHub login failed. Please try again.")


def create_app(origin, database, client="", secret=""):
    origin = origin.rstrip("/")
    url = urlsplit(origin)
    if (
        not url.hostname
        or url.path
        or url.query
        or url.fragment
        or url.username
        or not (url.scheme == "https" or url.scheme == "http" and url.hostname == "127.0.0.1")
    ):
        raise ValueError("Use HTTPS or local 127.0.0.1")
    app = Flask(__name__, static_folder=None, template_folder=str(SITE))
    app.config.update(MAX_CONTENT_LENGTH=16384, TRUSTED_HOSTS=[url.hostname])
    records = {lang: compatibility.catalog(lang) for lang in ("ja", "en")}
    # Link to the same record in both languages, even when the display name changes.
    for english, japanese in zip(records["en"]["apps"], records["ja"]["apps"], strict=True):
        name = english["name"].lower().replace("+", " plus ")
        slug = re.sub(r"[^a-z0-9]+", "-", name).strip("-")
        english["anchor"] = japanese["anchor"] = "app-" + slug
    # Change the URL whenever a deployed asset changes, even behind a caching proxy.
    app.jinja_env.globals["asset_versions"] = {
        name: hashlib.sha256((SITE / name).read_bytes()).hexdigest()[:16]
        for name in ("preferences.js", "style.css", "main.js")
    }
    callback = origin + "/auth/callback"
    cookie = {"secure": url.scheme == "https", "httponly": True, "samesite": "Lax"}
    configured = bool(client and client.strip() and secret and secret.strip())
    db = sqlite3.connect(database)
    db.executescript(SCHEMA)
    db.close()

    def connection():
        if "db" not in g:
            g.db = sqlite3.connect(database)
            g.db.row_factory = sqlite3.Row
        return g.db

    @app.teardown_appcontext
    def close(_error):
        if "db" in g:
            g.db.close()

    @app.before_request
    def protect():
        if request.method == "POST":
            if not request.is_json or request.headers.get("Origin", origin) != origin:
                abort(403)
            if not isinstance(request.get_json(), dict):
                abort(400)

    @app.after_request
    def headers(response):
        cache = "no-store"
        if response.status_code in (200, 206, 304):
            if request.endpoint == "asset":
                cache = "public, max-age=86400"
            elif request.endpoint == "files":
                cache = "public, no-cache"
        response.headers.update(
            {
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Cache-Control": cache,
            }
        )
        return response

    def create_session(db, kind, uid, login):
        raw = secrets.token_urlsafe(32)
        ttl = 86400 if kind == "web" else 30 * 86400
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?,?,?)", (digest(raw), kind, uid, login, int(time.time()) + ttl)
        )
        return raw

    def current(kind="web", required=True):
        if kind == "web":
            if request.method == "POST" and request.headers.get("Origin") != origin:
                abort(403)
            token = request.cookies.get(SESSION, "")
        else:
            token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        row = (
            connection()
            .execute(
                "SELECT * FROM sessions WHERE digest=? AND kind=? AND expires>?",
                (digest(token), kind, time.time()),
            )
            .fetchone()
        )
        if not row and required:
            abort(401)
        return row

    @app.get("/auth/login")
    def login():
        if not configured:
            abort(503, "GitHub login is not configured.")
        port = request.args.get("port", 0, type=int)
        challenge = request.args.get("challenge", "")
        if (port or challenge) and (not 1024 <= port <= 65535 or not re.fullmatch("[0-9a-f]{64}", challenge)):
            abort(400)
        state, browser, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        with connection() as db:
            for table in ("logins", "grants", "sessions"):
                db.execute(f"DELETE FROM {table} WHERE expires<=?", (time.time(),))
            db.execute(
                "INSERT INTO logins VALUES(?,?,?,?,?,?)",
                (digest(state), digest(browser), verifier, port, challenge, int(time.time()) + 600),
            )
        pkce = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        response = redirect(
            "https://github.com/login/oauth/authorize?"
            + urlencode(
                {
                    "client_id": client,
                    "redirect_uri": callback,
                    "state": state,
                    "code_challenge": pkce,
                    "code_challenge_method": "S256",
                    "scope": "",
                }
            )
        )
        response.set_cookie("wh_flow", browser, max_age=600, **cookie)
        return response

    @app.get("/auth/callback")
    def complete():
        with connection() as db:
            flow = db.execute(
                "DELETE FROM logins WHERE state=? AND browser=? AND expires>? RETURNING *",
                (
                    digest(request.args.get("state", "")),
                    digest(request.cookies.get("wh_flow", "")),
                    time.time(),
                ),
            ).fetchone()
        if not configured or not flow or not request.args.get("code"):
            return redirect("/login?login=failed")
        uid, name = identify(client, secret, callback, request.args["code"], flow["verifier"])
        with connection() as db:
            if flow["port"]:
                code = secrets.token_urlsafe(32)
                db.execute(
                    "INSERT INTO grants VALUES(?,?,?,?,?)",
                    (digest(code), flow["challenge"], uid, name, int(time.time()) + 60),
                )
                response = redirect(f"http://127.0.0.1:{flow['port']}/finish?code={code}")
            else:
                response = redirect("/reports")
                response.set_cookie(SESSION, create_session(db, "web", uid, name), **cookie)
        response.delete_cookie("wh_flow")
        return response

    def field(key, maximum):
        value = request.json.get(key)
        if not isinstance(value, str) or not 0 < len(value.strip()) <= maximum or "\0" in value:
            abort(400)
        return value.strip()

    @app.post("/api/exchange")
    def exchange():
        with connection() as db:
            grant = db.execute(
                "DELETE FROM grants WHERE code=? AND challenge=? AND expires>? RETURNING *",
                (digest(field("code", 80)), digest(field("verifier", 80)), time.time()),
            ).fetchone()
            if not grant:
                abort(401)
            return jsonify(
                token=create_session(db, "app", grant["uid"], grant["login"]), login=grant["login"]
            )

    @app.post("/api/logout")
    def logout():
        desktop = "Authorization" in request.headers
        user = current("app" if desktop else "web")
        with connection() as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (user["digest"],))
        response = jsonify(ok=True)
        if not desktop:
            response.delete_cookie(SESSION)
        return response

    @app.get("/api/ready")
    def ready():
        return jsonify(configured=configured)

    @app.get("/api/issues")
    def issues():
        user = current()
        if user["uid"] != OWNER:
            abort(403)
        resolved = request.args.get("status") == "resolved"
        cursor = request.args.get("before", 2**63 - 1, type=int)
        if not 0 < cursor < 2**63:
            abort(400)
        rows = (
            connection()
            .execute(
                "SELECT id,title,body,created,resolved FROM reports WHERE (resolved IS NOT NULL)=? "
                "AND id<? ORDER BY id DESC LIMIT 21",
                (resolved, cursor),
            )
            .fetchall()
        )
        return jsonify(
            items=[dict(r) for r in rows[:20]],
            more=len(rows) > 20,
            login=user["login"],
        )

    @app.post("/api/issues")
    def publish():
        user = current("app")
        title, body = field("title", 100), field("body", 2000)
        now = int(time.time())
        with connection() as db:
            db.execute("BEGIN IMMEDIATE")
            total = db.execute(
                "SELECT count(*) FROM reports WHERE uid=? AND created>?", (user["uid"], now - 3600)
            ).fetchone()[0]
            if total >= 10:
                abort(429)
            key = db.execute(
                "INSERT INTO reports(uid,title,body,created) VALUES(?,?,?,?)", (user["uid"], title, body, now)
            ).lastrowid
        return jsonify(id=key), 201

    @app.post("/api/issues/<int:key>/resolve")
    def resolve(key):
        if current()["uid"] != OWNER:
            abort(403)
        with connection() as db:
            if (
                key >= 2**63
                or not db.execute(
                    "UPDATE reports SET resolved=? WHERE id=? AND resolved IS NULL", (int(time.time()), key)
                ).rowcount
            ):
                abort(409)
        return jsonify(ok=True)

    @app.get("/api/mine")
    def mine():
        user = current("app")
        rows = connection().execute(
            "SELECT id,title,resolved,seen FROM reports WHERE uid=? "
            "ORDER BY (resolved IS NOT NULL AND seen IS NULL) DESC,id DESC LIMIT 50",
            (user["uid"],),
        )
        return jsonify(login=user["login"], items=[dict(r) for r in rows])

    @app.post("/api/seen")
    def seen():
        user = current("app")
        ids = request.json.get("ids")
        if (
            not isinstance(ids, list)
            or len(ids) > 50
            or any(type(i) is not int or not 0 < i < 2**63 for i in ids)
        ):
            abort(400)
        with connection() as db:
            db.executemany(
                "UPDATE reports SET seen=? WHERE id=? AND uid=? AND resolved IS NOT NULL",
                [(int(time.time()), i, user["uid"]) for i in ids],
            )
        return jsonify(ok=True)

    def gate(kind, heading, english, status, fixed_lang=None):
        return render_template(
            "gate.html", kind=kind, heading=heading, english=english,
            configured=configured, failed=request.args.get("login") == "failed",
            fixed_lang=fixed_lang,
        ), status

    @app.errorhandler(404)
    def missing(_error):
        if request.path.startswith("/api/"):
            return jsonify(error="Not found"), 404
        path = request.path
        fixed_lang = next(
            (lang for lang in ("en", "ja") if path == f"/{lang}" or path.startswith(f"/{lang}/")),
            None,
        )
        return gate("missing", "ページが見つかりません", "Page not found", 404, fixed_lang=fixed_lang)

    @app.get("/robots.txt")
    def robots():
        return app.response_class(
            f"User-agent: *\nDisallow: /api/\nDisallow: /auth/\nSitemap: {origin}/sitemap.xml\n",
            mimetype="text/plain",
        )

    @app.get("/sitemap.xml")
    def sitemap():
        paths = ["/", "/ja", "/en"]
        paths.extend(f"/{lang}/compatibility" for lang in records)
        paths.extend(f"/{lang}/guides/{slug}" for lang in records for slug in GUIDES)
        return app.response_class(
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(f"<url><loc>{origin}{path}</loc></url>" for path in paths)
            + "</urlset>",
            mimetype="application/xml",
        )

    @app.get("/login")
    @app.get("/reports")
    def inbox():
        user = current(required=False)
        if not user:
            if request.path == "/reports":
                return redirect("/login")
            return gate("login", "ログイン", "Sign in", 200)
        if user["uid"] != OWNER:
            return gate("denied", "管理者専用ページです", "Administrators only", 403)
        if request.path == "/login":
            return redirect("/reports")
        return send_from_directory(SITE, "reports.html")

    @app.get("/")
    @app.get("/ja", defaults={"language": "ja"}, strict_slashes=False)
    @app.get("/en", defaults={"language": "en"}, strict_slashes=False)
    @app.get("/<language>/guides/<topic>", strict_slashes=False)
    @app.get("/<language>/compatibility", defaults={"compare": True}, strict_slashes=False)
    def index(language=None, topic=None, compare=False):
        if language is not None and language not in records:
            abort(404)
        if topic is not None and topic not in GUIDES:
            abort(404)
        if language is not None and request.path.endswith("/"):
            query = "?" + request.query_string.decode("latin-1") if request.query_string else ""
            return redirect(request.path[:-1] + query, code=308)
        if language is None:
            preferred = (tag.lower().split("-")[0] for tag, weight in request.accept_languages if weight > 0)
            language = next((lang for lang in preferred if lang in {"ja", "en"}), "en")
        page = app.make_response(render_template(
            "index.html", language=language, origin=origin, version=VERSION, records=records[language],
            topic=topic, compare=compare,
        ))
        page.headers["Content-Language"] = language
        if request.path == "/":
            page.vary.add("Accept-Language")
        return page

    @app.get("/assets/<name>")
    def asset(name):
        if name in {"plan-en.pdf", "plan-ja.pdf"}:
            return send_from_directory(SITE / "assets", name, mimetype="application/pdf")
        if name == "welcome.png":
            return send_from_directory(SITE.parent / "docs/images", name)
        if not re.fullmatch(r"[a-zA-Z0-9-]+\.(?:png|jpg|svg|webp|ttf|txt)|(?:0[1-5]-[a-z]+|file-sets|folders|running)\.(?:mp4|vtt)", name):
            abort(404)
        return send_from_directory(SITE / "assets", name, conditional=True)

    @app.get("/<path:name>")
    def files(name):
        if re.fullmatch(r"google[a-f0-9]{16}\.html", name) or name == "BingSiteAuth.xml":
            return send_from_directory(SITE / "verification", name)
        if re.fullmatch(r"[a-f0-9]{32}\.txt", name):
            return send_from_directory(SITE / "indexnow", name, mimetype="text/plain")
        if name not in {"gate.js", "main.js", "issues.js", "preferences.js", "style.css"}:
            abort(404)
        return send_from_directory(SITE, name, conditional=True)

    return app


if __name__ == "__main__":
    from waitress import serve

    os.umask(0o077)
    serve(
        create_app(
            os.environ["WH_ORIGIN"],
            os.environ["WH_DATABASE"],
            os.getenv("WH_CLIENT_ID"),
            os.getenv("WH_CLIENT_SECRET"),
        ),
        host="127.0.0.1",
        port=int(os.getenv("WH_PORT", "4173")),
    )
