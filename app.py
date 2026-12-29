"""Kudos system: Flask + SQLite. See SPECIFICATION.md for the full design."""
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Flask, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

MAX_MESSAGE_LENGTH = 500
MAX_REASON_LENGTH = 200
PAGE_SIZE = 20
RATE_LIMIT_PER_HOUR = 5
DUPLICATE_WINDOW_SECONDS = 60
BLOCKED_WORDS = {"idiot", "stupid", "hate", "loser"}  # small demo list, extend as needed


def utc_now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("KUDOS_SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.path.join(BASE_DIR, "kudos.db"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    if test_config:
        app.config.update(test_config)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(os.path.join(BASE_DIR, "kudos.log"))]
        if not app.config.get("TESTING")
        else [logging.StreamHandler()],
    )

    # ---------- database ----------
    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db(seed=True):
        db = sqlite3.connect(app.config["DATABASE"])
        with open(os.path.join(BASE_DIR, "schema.sql")) as f:
            db.executescript(f.read())
        if seed and db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            users = [
                ("Admin Amy", "admin@example.com", "admin123", "admin"),
                ("Alice Brown", "alice@example.com", "password123", "user"),
                ("Bob Johnson", "bob@example.com", "password123", "user"),
                ("Carol Lee", "carol@example.com", "password123", "user"),
                ("Dev Patel", "dev@example.com", "password123", "user"),
            ]
            for name, email, pw, role in users:
                db.execute(
                    "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                    (name, email, generate_password_hash(pw), role),
                )
        db.commit()
        db.close()

    app.init_db = init_db
    if not os.path.exists(app.config["DATABASE"]):
        init_db()

    # ---------- helpers ----------
    def error(message, status):
        return jsonify({"error": message}), status

    def current_user():
        uid = session.get("user_id")
        if uid is None:
            return None
        row = get_db().execute(
            "SELECT id, name, email, role FROM users WHERE id = ? AND is_active = 1", (uid,)
        ).fetchone()
        return row

    def login_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if current_user() is None:
                if request.path.startswith("/api/"):
                    return error("Please sign in.", 401)
                return redirect(url_for("login_page"))
            return fn(*args, **kwargs)
        return wrapper

    def admin_required(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            if current_user()["role"] != "admin":
                if request.path.startswith("/api/"):
                    return error("Administrator access required.", 403)
                return "Forbidden", 403
            return fn(*args, **kwargs)
        return wrapper

    def kudos_to_dict(row):
        return {
            "id": row["id"],
            "sender": row["sender_name"],
            "recipient": row["recipient_name"],
            "message": row["message"],
            "created_at": row["created_at"],
        }

    KUDOS_SELECT = """
        SELECT k.*, s.name AS sender_name, r.name AS recipient_name
        FROM kudos k
        JOIN users s ON s.id = k.sender_id
        JOIN users r ON r.id = k.recipient_id
    """

    # ---------- pages ----------
    @app.get("/")
    @login_required
    def dashboard():
        return render_template("dashboard.html", user=current_user())

    @app.get("/login")
    def login_page():
        return render_template("login.html")

    @app.get("/admin")
    @admin_required
    def moderation_page():
        return render_template("moderation.html", user=current_user())

    # ---------- auth API ----------
    @app.post("/api/login")
    def api_login():
        data = request.get_json(silent=True) or {}
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        row = get_db().execute(
            "SELECT * FROM users WHERE lower(email) = ? AND is_active = 1", (email,)
        ).fetchone()
        if row is None or not check_password_hash(row["password_hash"], password):
            return error("Invalid email or password.", 401)
        session.clear()
        session["user_id"] = row["id"]
        return jsonify({"name": row["name"], "role": row["role"]})

    @app.post("/api/logout")
    @login_required
    def api_logout():
        session.clear()
        return jsonify({"ok": True})

    # ---------- users and feed ----------
    @app.get("/api/users")
    @login_required
    def api_users():
        rows = get_db().execute(
            "SELECT id, name FROM users WHERE is_active = 1 AND id != ? ORDER BY name",
            (current_user()["id"],),
        ).fetchall()
        return jsonify([{"id": r["id"], "name": r["name"]} for r in rows])

    @app.get("/api/kudos")
    @login_required
    def api_feed():
        try:
            page = max(1, int(request.args.get("page", 1)))
        except ValueError:
            return error("Page must be a number.", 400)
        rows = get_db().execute(
            KUDOS_SELECT
            + " WHERE k.is_visible = 1 AND k.is_deleted = 0"
            + " ORDER BY k.created_at DESC, k.id DESC LIMIT ? OFFSET ?",
            (PAGE_SIZE + 1, (page - 1) * PAGE_SIZE),
        ).fetchall()
        return jsonify(
            {"kudos": [kudos_to_dict(r) for r in rows[:PAGE_SIZE]], "has_more": len(rows) > PAGE_SIZE}
        )

    @app.post("/api/kudos")
    @login_required
    def api_create_kudos():
        user = current_user()
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return error("Request must be JSON.", 400)

        message = str(data.get("message", "")).strip()
        if not message:
            return error("Please write a message.", 400)
        if len(message) > MAX_MESSAGE_LENGTH:
            return error(f"Message is too long (max {MAX_MESSAGE_LENGTH} characters).", 400)

        try:
            recipient_id = int(data.get("recipient_id"))
        except (TypeError, ValueError):
            return error("Please choose a colleague.", 400)
        if recipient_id == user["id"]:
            return error("You cannot give kudos to yourself.", 400)

        db = get_db()
        recipient = db.execute(
            "SELECT id FROM users WHERE id = ? AND is_active = 1", (recipient_id,)
        ).fetchone()
        if recipient is None:
            return error("That colleague was not found.", 400)

        words = {w.strip(".,!?;:'\"").lower() for w in message.split()}
        if words & BLOCKED_WORDS:
            return error("Please keep messages positive and respectful.", 400)

        now = utc_now()
        dup_cutoff = iso(now - timedelta(seconds=DUPLICATE_WINDOW_SECONDS))
        duplicate = db.execute(
            "SELECT 1 FROM kudos WHERE sender_id = ? AND recipient_id = ? AND message = ? AND created_at >= ?",
            (user["id"], recipient_id, message, dup_cutoff),
        ).fetchone()
        if duplicate:
            return error("You already sent this kudos a moment ago.", 400)

        hour_cutoff = iso(now - timedelta(hours=1))
        sent = db.execute(
            "SELECT COUNT(*) FROM kudos WHERE sender_id = ? AND created_at >= ?",
            (user["id"], hour_cutoff),
        ).fetchone()[0]
        if sent >= RATE_LIMIT_PER_HOUR:
            return error(f"Limit reached ({RATE_LIMIT_PER_HOUR} kudos per hour). Please try again later.", 429)

        cur = db.execute(
            "INSERT INTO kudos (sender_id, recipient_id, message, created_at) VALUES (?, ?, ?, ?)",
            (user["id"], recipient_id, message, iso(now)),
        )
        db.commit()
        app.logger.info("kudos %s created by user %s for user %s", cur.lastrowid, user["id"], recipient_id)
        return jsonify({"id": cur.lastrowid}), 201

    # ---------- moderation ----------
    @app.get("/api/admin/kudos")
    @admin_required
    def api_admin_list():
        status = request.args.get("status", "all")
        where = {
            "all": "1 = 1",
            "visible": "k.is_visible = 1 AND k.is_deleted = 0",
            "hidden": "k.is_visible = 0 AND k.is_deleted = 0",
            "deleted": "k.is_deleted = 1",
        }.get(status)
        if where is None:
            return error("Status must be all, visible, hidden or deleted.", 400)
        rows = get_db().execute(
            KUDOS_SELECT + f" WHERE {where} ORDER BY k.created_at DESC, k.id DESC LIMIT 200"
        ).fetchall()
        result = []
        for r in rows:
            item = kudos_to_dict(r)
            item.update(
                status="deleted" if r["is_deleted"] else ("visible" if r["is_visible"] else "hidden"),
                moderation_reason=r["moderation_reason"],
                moderated_at=r["moderated_at"],
            )
            result.append(item)
        return jsonify(result)

    def moderate(kudos_id, action):
        db = get_db()
        row = db.execute("SELECT * FROM kudos WHERE id = ?", (kudos_id,)).fetchone()
        if row is None:
            return error("Kudos not found.", 404)

        reason = None
        if action in ("hide", "delete"):
            data = request.get_json(silent=True) or {}
            reason = str(data.get("reason", "")).strip()
            if not reason:
                return error("A reason is required.", 400)
            if len(reason) > MAX_REASON_LENGTH:
                return error(f"Reason is too long (max {MAX_REASON_LENGTH} characters).", 400)
        if action == "unhide" and row["is_deleted"]:
            return error("Deleted kudos cannot be restored.", 400)

        updates = {
            "hide": ("is_visible = 0", ()),
            "unhide": ("is_visible = 1", ()),
            "delete": ("is_deleted = 1, is_visible = 0", ()),
        }[action]
        db.execute(
            f"UPDATE kudos SET {updates[0]}, moderated_by = ?, moderated_at = ?, moderation_reason = ? WHERE id = ?",
            (current_user()["id"], iso(utc_now()), reason, kudos_id),
        )
        db.commit()
        app.logger.info("MODERATION kudos=%s action=%s by=%s reason=%r", kudos_id, action, current_user()["id"], reason)
        return jsonify({"ok": True})

    @app.post("/api/admin/kudos/<int:kudos_id>/hide")
    @admin_required
    def api_hide(kudos_id):
        return moderate(kudos_id, "hide")

    @app.post("/api/admin/kudos/<int:kudos_id>/unhide")
    @admin_required
    def api_unhide(kudos_id):
        return moderate(kudos_id, "unhide")

    @app.post("/api/admin/kudos/<int:kudos_id>/delete")
    @admin_required
    def api_delete(kudos_id):
        return moderate(kudos_id, "delete")

    # ---------- errors ----------
    @app.errorhandler(404)
    def not_found(_e):
        if request.path.startswith("/api/"):
            return error("Not found.", 404)
        return "Page not found", 404

    @app.errorhandler(500)
    def server_error(e):
        app.logger.exception("Unexpected error: %s", e)
        return error("Something went wrong. Please try again.", 500)

    return app


if __name__ == "__main__":
    create_app().run(debug=False, port=5000)
