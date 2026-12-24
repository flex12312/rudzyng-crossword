import json
import os
import secrets
import time

from flask import abort, redirect, render_template, request, session, url_for

from catalog import catalogue, configure, load_scenes, manifest, transaction
from portal import PortalError, valid_session_id


def create_app(test_config=None, portal_client=None):
    app, portal, path = configure("editor", test_config, portal_client)
    scenes = load_scenes()

    def teacher(sid):
        try:
            player = portal.player(sid)
        except PortalError:
            abort(503, "Нет связи с Рудзынгом.")
        if not player or player["user_id"] not in app.config["TEACHER_IDS"]:
            abort(403, "Доступ только для учителей.")
        return player["user_id"]

    @app.get("/start")
    def start():
        sid = request.args.get("sessionId", "")
        if not valid_session_id(sid):
            abort(400)
        uid = teacher(sid)
        session.clear()
        session["editor"] = "editor:" + secrets.token_urlsafe(32)
        session["csrf"] = secrets.token_urlsafe()
        with transaction(path) as db:
            db.execute("DELETE FROM sessions WHERE id LIKE 'editor:%' AND updated < unixepoch()-3600")
            db.execute("INSERT INTO sessions VALUES (?,?,unixepoch())",
                       (session["editor"], json.dumps([sid, uid])))
        return redirect(url_for("home"), 303)

    @app.route("/", methods=["GET", "POST"])
    def home():
        with transaction(path) as db:
            row = db.execute("SELECT data, updated FROM sessions WHERE id=?", (session.get("editor"),)).fetchone()
        if not row or time.time()-row[1] > 3600:
            abort(403, "Откройте редактор из Рудзынга.")
        sid, uid = json.loads(row[0])
        if teacher(sid) != uid:
            abort(403)
        n = request.values.get("scene", 1, type=int)
        if n not in range(1, len(scenes)+1):
            abort(400)
        items = scenes[n-1]["items"]
        error = ""
        with transaction(path) as db:
            missions = catalogue(db, scenes)
            if request.method == "POST":
                token = request.form.get("csrf", "")
                if not token.isascii() or not secrets.compare_digest(session["csrf"], token):
                    abort(400)
                name = " ".join(request.form.get("name", "").split())
                raw = request.form.getlist("item")
                tasks = sorted({i for i in range(len(items)) if str(i) in raw})
                if not 2 <= len(name) <= 32:
                    error = "Введите название длиной от 2 до 32 знаков."
                elif len(tasks) < 4 or len(tasks) != len(raw):
                    error = "Выберите хотя бы 4 разных слова."
                elif any(m["name"].casefold() == name.casefold() for m in missions.values()):
                    error = "Такое название уже есть."
                else:
                    mid = max(missions)+1
                    db.execute("INSERT INTO missions VALUES (?,?,?,?)", (mid, name, n, json.dumps(tasks)))
                    return redirect(url_for("home", scene=n, saved=mid), 303)
        return render_template("editor.html", scenes=scenes, n=n, items=items,
                               error=error, missions=missions, saved=request.args.get("saved", type=int))

    @app.get("/missions.json")
    def listing():
        with transaction(path) as db:
            return app.json.response(manifest(catalogue(db, scenes))), {
                "Content-Disposition": "attachment; filename=missions.json"}

    return app


app = create_app()
if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", 8092)))
