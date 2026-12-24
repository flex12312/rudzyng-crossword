import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import Flask, request
from flask.sessions import SecureCookieSessionInterface
from portal import PORTAL_URL, Portal

ROOT = Path(__file__).resolve().parent


@contextmanager
def transaction(path):
    db = sqlite3.connect(path, timeout=8)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db
    finally:
        db.close()


class PortalCookies(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return request.is_secure or super().get_cookie_secure(app)

    def get_cookie_samesite(self, app):
        return "None" if self.get_cookie_secure(app) else "Lax"


def configure(name, config, client):
    app = Flask(name, root_path=str(ROOT))
    app.session_interface = PortalCookies()
    app.config.from_mapping(
        SECRET_KEY=os.getenv("RUDZYNG_SECRET_KEY") or os.getenv("SECRET_KEY"),
        DATABASE=os.getenv("RUDZYNG_DATABASE") or str(ROOT / "instance" / "crossword.db"),
        API_KEY=os.getenv("RUDZYNG_API_KEY", ""),
        API_URL=os.getenv("RUDZYNG_API_URL") or PORTAL_URL + ":9001/api",
        TEACHER_IDS=set(os.getenv("RUDZYNG_EDITOR_TEACHER_IDS", "").replace(" ", "").split(",")) - {""},
        SESSION_COOKIE_NAME="crossword_" + name.strip("_"), MAX_CONTENT_LENGTH=16384,
    )
    app.config.update(config or {})
    path = Path(app.config["DATABASE"])
    path.parent.mkdir(exist_ok=True, parents=True)
    with transaction(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, data TEXT, updated INTEGER)")
        db.execute("CREATE TABLE IF NOT EXISTS missions (id INTEGER PRIMARY KEY, title TEXT UNIQUE, scene INTEGER, items TEXT)")
        if not app.secret_key:
            db.execute("INSERT OR IGNORE INTO settings VALUES (?,?)", (name, secrets.token_hex(32)))
            app.secret_key = db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()[0]
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SECURE"] = os.getenv("RUDZYNG_HTTPS") == "1"
    app.json.ensure_ascii = False

    @app.after_request
    def protect(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
            f"frame-ancestors 'self' {PORTAL_URL} {PORTAL_URL}:* https://*.xn--c1abjyms2d.xn--p1ai:*"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if response.mimetype != "image/webp":
            response.headers["Cache-Control"] = "no-store"
        return response

    return app, client or Portal(app.config["API_URL"], app.config["API_KEY"]), path


def load_scenes():
    return json.loads((ROOT / "rounds.json").read_text(encoding="utf-8"))


def catalogue(db, scenes):
    missions = {i: dict(scene=i, name=s["name"], description=s["description"],
                        tasks=list(range(len(s["items"])))) for i, s in enumerate(scenes, 1)}
    for key, title, scene, raw in db.execute("SELECT * FROM missions ORDER BY id"):
        tasks = json.loads(raw)
        source = scenes[scene-1]
        description = source["name"] + " · " + ", ".join(source["items"][i][0] for i in tasks)
        missions[key] = dict(scene=scene, name=title, description=description, tasks=tasks)
    return missions


def manifest(missions):
    return [{"MissionId": key, "NameMission": val["name"], "DescriptionMission": val["description"]}
            for key, val in missions.items()]
