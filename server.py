import json
import os
import secrets
import time
from contextlib import contextmanager

from flask import abort, redirect, render_template, request, session, url_for

from catalog import catalogue, configure, load_scenes, manifest, transaction
from portal import PORTAL_URL, PortalError, valid_session_id


def new_game(mid, mission):
    return dict(id=secrets.token_hex(12), mission=mid, order=mission["tasks"], hits=[],
                letters={}, started=None, elapsed=0, seconds=None, mistakes=0, hints=0, sync=None)


def score(g):
    return 3 if not g["hints"] else 2 if g["hints"] <= 2 else 1


def puzzle(game, items):
    cells = {}
    clues = []
    for i in game["order"]:
        word, translation, x, y, down = items[i]
        keys = []
        for offset, letter in enumerate(word):
            key = str((y + down * offset) * 10 + x + (1-down) * offset)
            cells[key] = letter
            keys.append(key)
        clues.append(dict(keys=keys, text=translation.capitalize(), down=down))
    return cells, clues


def create_app(test_config=None, portal_client=None):
    app, portal, path = configure("game", test_config, portal_client)
    scenes = load_scenes()

    @contextmanager
    def state(write=False):
        with transaction(path) as db:
            missions = catalogue(db, scenes)
            row = db.execute("SELECT data FROM sessions WHERE id=?", (session.get("sid"),)).fetchone()
            if row:
                s = json.loads(row[0])
            else:
                session["sid"] = secrets.token_urlsafe(32)
                db.execute("DELETE FROM sessions WHERE updated < unixepoch()-2592000")
                s = dict(csrf=secrets.token_urlsafe(), player=None, portal=None, best={}, games={},
                         active=1, warning="", revision=0)
            if write:
                token = request.form.get("csrf", "")
                if not token.isascii() or not secrets.compare_digest(token, s["csrf"]):
                    abort(400)
            key = str(s["active"])
            if key not in s["games"]:
                s["games"][key] = new_game(s["active"], missions[s["active"]])
            yield s, missions, s["games"][key]
            db.execute("INSERT OR REPLACE INTO sessions VALUES (?,?,unixepoch())",
                       (session["sid"], json.dumps(s, ensure_ascii=False)))

    def sync():
        with state() as (s, _, g):
            if not s["player"] or not s["portal"] or g["sync"] != "pending":
                return
            g["sync"] = "sending"
            token, key, gid = s["portal"], str(g["mission"]), g["id"]
        try:
            portal.points(token, g["mission"], score(g), g["seconds"])
        except PortalError:
            status = "unknown"
        else:
            status = "saved"
        profile = None
        if status == "saved":
            try:
                profile = portal.player(token)
            except PortalError:
                pass
        with state() as (s, _, _):
            saved = s["games"].get(key)
            if saved and saved["id"] == gid:
                saved["sync"] = status
            if profile and s["portal"] == token and s["player"] and profile["user_id"] == s["player"]["user_id"]:
                s["player"] = profile

    @app.get("/missions.json")
    def listing():
        with transaction(path) as db:
            return manifest(catalogue(db, scenes))

    @app.get("/start")
    def start():
        sid = request.args.get("sessionId", "")
        if not sid:
            return redirect(url_for("home"), 303)
        if not valid_session_id(sid):
            abort(400)
        warning = ""
        try:
            player = portal.player(sid)
        except PortalError:
            player = None
            warning = "Нет связи с Рудзынгом. Можно играть локально."
        with state() as (s, missions, _):
            previous = s["player"]
            if player:
                sid = player.pop("session_id", sid)
            if sid != s["portal"] or (previous and (not player or previous["user_id"] != player["user_id"])):
                s.update(games={}, active=1, csrf=secrets.token_urlsafe())
                if not (previous and player and previous["user_id"] == player["user_id"]):
                    s["best"] = {}
            s.update(portal=sid, player=player, warning=warning)
            mid = request.args.get("missionId", type=int)
            if mid in missions:
                current = s["games"].get(str(s["active"]))
                if current and current["started"] and current["seconds"] is None and mid != s["active"]:
                    current["elapsed"] += time.time() - current["started"]
                    current["started"] = None
                s["active"] = mid
            s["revision"] += 1
        sync()
        return redirect(url_for("home"), 303)

    @app.get("/")
    def home():
        with state() as (s, missions, g):
            if g["started"] is None and g["seconds"] is None:
                g["started"] = time.time()
            mission = missions[g["mission"]]
            scene = scenes[mission["scene"]-1]
            _, clues = puzzle(g, scene["items"])
            return render_template("game.html", s=s, missions=missions, g=g, m=mission,
                                   clues=clues, points=score(g),
                                   register=PORTAL_URL + "/Account/Register")

    @app.post("/play")
    def play():
        finish = False
        with state(True) as (s, missions, g):
            if request.form.get("revision") != str(s["revision"]):
                abort(409)
            s["revision"] += 1
            action = request.form.get("action")
            m = missions[g["mission"]]
            items = scenes[m["scene"]-1]["items"]
            key = str(g["mission"])
            if action == "open":
                mid = request.form.get("mid", type=int)
                if mid not in missions:
                    abort(400)
                if g["seconds"] is None and g["started"] is not None:
                    g["elapsed"] = g.get("elapsed",0) + time.time() - g["started"]
                    g["started"] = None
                s["active"] = mid
            elif action == "replay" and g["seconds"] is not None:
                s["games"][key] = new_game(g["mission"], m)
            elif action in ("letter", "hint") and g["seconds"] is None:
                cells, clues = puzzle(g, items)
                cell = request.form.get("cell", "")
                if cell not in cells or cell in g["letters"]:
                    abort(400)
                expected = cells[cell]
                if action == "hint":
                    g["hints"] += 1
                elif request.form.get("letter", "").upper().replace("Æ", "Ӕ").replace("Ё", "Ӕ") != expected:
                    g["mistakes"] += 1
                    return dict(correct=False, revision=s["revision"])
                g["letters"][cell] = expected
                g["hits"] = [i for i, clue in enumerate(clues)
                             if all(k in g["letters"] for k in clue["keys"])]
                if len(g["letters"]) < len(cells):
                    return dict(correct=True, revision=s["revision"], letter=expected,
                                hits=g["hits"], hints=g["hints"])
                g["seconds"] = max(1, round(time.time() - (g["started"] or time.time()) + g["elapsed"]))
                g["sync"] = "pending" if s["portal"] and not s["warning"] else None
                s["best"][key] = max(s["best"].get(key, 0), score(g))
                finish = True
            else:
                abort(400)
        if finish or action == "open":
            sync()
        return redirect(url_for("home"), 303)

    @app.post("/login")
    def login():
        with state(True) as (s, _, g):
            sid = s["portal"]
            if request.form.get("revision") != str(s["revision"]):
                abort(409)
            if not sid or s["player"] or g["sync"] != "pending":
                return redirect(url_for("home"), 303)
        username = request.form.get("login", "").strip()
        password = request.form.get("password", "")
        if not (0 < len(username) <= 256 and 0 < len(password) <= 1024):
            abort(400)
        try:
            player = portal.login(sid, username, password)
        except PortalError:
            player = None
        if not player:
            return redirect(url_for("home", failed=1), 303)
        with state(True) as (s, _, current):
            if s["portal"] != sid or current["id"] != g["id"]:
                abort(409)
            s.update(portal=player.pop("session_id", sid), player=player, warning="")
            s["revision"] += 1
        sync()
        return redirect(url_for("home"), 303)

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", 8091)))
