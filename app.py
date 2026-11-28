import os
import sqlite3
import secrets
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, request, jsonify, session, render_template, redirect, url_for, flash, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from PIL import Image, UnidentifiedImageError
from workers import wsgi

try:
    from pyodide.ffi import run_sync
except ImportError:
    run_sync = None

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
# Local development can create this directory; Workers may have a read-only filesystem.
try:
    UPLOAD_DIR.mkdir(exist_ok=True)
except OSError:
    pass
DB_PATH = BASE_DIR / "buzzline.db"
SECRET_FILE = BASE_DIR / ".secret_key"
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024

def load_or_create_secret():
    """Read the configured secret without requesting randomness during Worker startup."""
    return os.environ.get(
        "BUZZLINE_SECRET_KEY",
        "LOCAL-ONLY-CHANGE-ME-BUZZLINE-SECRET-KEY",
    )

app = Flask(__name__)
app.config.update(
    SECRET_KEY=load_or_create_secret(),
    MAX_CONTENT_LENGTH=MAX_IMAGE_BYTES + 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,  # 30 days
)

D1_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS buzzes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body TEXT NOT NULL,
    image_name TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS favorites (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    buzz_id INTEGER NOT NULL REFERENCES buzzes(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, buzz_id)
);
CREATE TABLE IF NOT EXISTS rebuzzes (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    buzz_id INTEGER NOT NULL REFERENCES buzzes(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, buzz_id)
);
"""
_d1_schema_ready = False


def _to_python(value):
    converter = getattr(value, "to_py", None)
    return converter() if callable(converter) else value


class _D1Cursor:
    def __init__(self, rows=None, lastrowid=None):
        self._rows = rows or []
        self.lastrowid = lastrowid

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows


class _D1Connection:
    """Small synchronous adapter for the existing Flask SQLite-style queries."""
    def __init__(self, binding):
        self.binding = binding

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=()):
        statement = self.binding.prepare(sql)
        if params:
            statement = statement.bind(*params)

        is_read = sql.lstrip().upper().startswith(("SELECT", "WITH", "PRAGMA"))
        try:
            if is_read:
                result = _to_python(run_sync(statement.all()))
                rows = _to_python(result.get("results", []))
                return _D1Cursor(rows=rows)
            result = _to_python(run_sync(statement.run()))
            meta = _to_python(result.get("meta", {}))
            return _D1Cursor(lastrowid=meta.get("last_row_id"))
        except Exception as exc:
            if "UNIQUE constraint failed" in str(exc):
                raise sqlite3.IntegrityError(str(exc)) from exc
            raise


def db():
    global _d1_schema_ready
    try:
        worker_env = request.environ.get("workers.env")
    except RuntimeError:
        worker_env = None

    if worker_env is not None:
        binding = getattr(worker_env, "DB", None)
        if binding is None:
            raise RuntimeError("Cloudflare D1 binding 'DB' is missing. Add a D1 database binding named DB to this Worker.")
        if run_sync is None:
            raise RuntimeError("The Cloudflare Python runtime bridge is unavailable.")
        if not _d1_schema_ready:
            run_sync(binding.exec(D1_SCHEMA))
            _d1_schema_ready = True
        return _D1Connection(binding)

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL COLLATE NOCASE UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS buzzes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            body TEXT NOT NULL,
            image_name TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS favorites (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            buzz_id INTEGER NOT NULL REFERENCES buzzes(id) ON DELETE CASCADE,
            PRIMARY KEY (user_id, buzz_id)
        );
        CREATE TABLE IF NOT EXISTS rebuzzes (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            buzz_id INTEGER NOT NULL REFERENCES buzzes(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, buzz_id)
        );
        """)

def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    with db() as con:
        return con.execute("SELECT id, username FROM users WHERE id = ?", (uid,)).fetchone()

def login_user(user_id):
    """Establish a long-lived session for the given user."""
    session.clear()
    session.permanent = True
    session["user_id"] = user_id
    session["csrf"] = secrets.token_urlsafe(24)

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def save_image(file):
    if not file or not file.filename:
        return None
    if not allowed_file(file.filename):
        raise ValueError("Please use a PNG, JPG, GIF, or WebP image.")
    file.stream.seek(0, os.SEEK_END)
    size = file.stream.tell()
    file.stream.seek(0)
    if size > MAX_IMAGE_BYTES:
        raise ValueError("Images must be 5 MB or smaller.")
    try:
        image = Image.open(file.stream)
        image.verify()
    except (UnidentifiedImageError, OSError):
        raise ValueError("That file doesn't look like a valid image.")
    finally:
        file.stream.seek(0)
    ext = file.filename.rsplit(".", 1)[1].lower()
    name = secrets.token_hex(16) + "." + ext
    file.save(UPLOAD_DIR / name)
    return name

def require_user():
    user = current_user()
    if not user:
        return None
    return user

# ── Browser pages ──────────────────────────────────────────────────────────

@app.get("/")
def home():
    if not current_user():
        return redirect(url_for("login"))
    return render_template("home.html", user=current_user())

@app.get("/explore")
def explore():
    if not current_user():
        return redirect(url_for("login"))
    return render_template("explore.html", user=current_user())

@app.get("/profile")
def profile():
    if not current_user():
        return redirect(url_for("login"))
    return render_template("profile.html", user=current_user())

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not (3 <= len(username) <= 20) or not username.replace("_", "").isalnum():
            flash("Usernames must be 3–20 characters: letters, numbers, or underscores.")
        elif len(password) < 8:
            flash("Passwords need at least 8 characters.")
        else:
            try:
                with db() as con:
                    cur = con.execute(
                        "INSERT INTO users(username, password_hash, created_at) VALUES (?, ?, ?)",
                        (username, generate_password_hash(password), datetime.now(timezone.utc).isoformat())
                    )
                    login_user(cur.lastrowid)
                return redirect(url_for("home"))
            except sqlite3.IntegrityError:
                flash("That username is already taken.")
    return render_template("auth.html", mode="signup")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        with db() as con:
            user = con.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            login_user(user["id"])
            return redirect(url_for("home"))
        flash("Incorrect username or password.")
    return render_template("auth.html", mode="login")

@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ── JSON API ───────────────────────────────────────────────────────────────

@app.post("/api/signup")
def api_signup():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not (3 <= len(username) <= 20) or not username.replace("_", "").isalnum():
        return jsonify(error="Usernames must be 3–20 characters: letters, numbers, or underscores."), 400
    if len(password) < 8:
        return jsonify(error="Passwords need at least 8 characters."), 400
    try:
        with db() as con:
            cur = con.execute(
                "INSERT INTO users(username, password_hash, created_at) VALUES (?, ?, ?)",
                (username, generate_password_hash(password), datetime.now(timezone.utc).isoformat())
            )
            login_user(cur.lastrowid)
        return jsonify(ok=True), 201
    except sqlite3.IntegrityError:
        return jsonify(error="That username is already taken."), 409

@app.post("/api/login")
def api_login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    with db() as con:
        user = con.execute("SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify(error="Incorrect username or password."), 401
    login_user(user["id"])
    return jsonify(ok=True)

@app.get("/api/me")
def api_me():
    user = current_user()
    if not user:
        return jsonify(error="Sign in required."), 401
    return jsonify(id=user["id"], username=user["username"])

@app.get("/api/feed")
def api_feed():
    user = current_user()
    if not user:
        return jsonify(error="Sign in required."), 401
    with db() as con:
        rows = con.execute("""
            SELECT b.id, b.body, b.image_name, b.created_at, u.username,
                   EXISTS(SELECT 1 FROM favorites f WHERE f.buzz_id=b.id AND f.user_id=?) AS favorited,
                   (SELECT COUNT(*) FROM favorites f WHERE f.buzz_id=b.id) AS favorite_count,
                   (SELECT COUNT(*) FROM rebuzzes r WHERE r.buzz_id=b.id) AS rebuzz_count
            FROM buzzes b JOIN users u ON u.id=b.user_id
            ORDER BY b.id DESC LIMIT 100
        """, (user["id"],)).fetchall()
    return jsonify(buzzes=[dict(r) for r in rows])

@app.get("/api/explore")
def api_explore():
    """Explore: recent buzzes ranked by engagement (favorites + rebuzzes), then recency."""
    user = current_user()
    if not user:
        return jsonify(error="Sign in required."), 401
    with db() as con:
        rows = con.execute("""
            SELECT b.id, b.body, b.image_name, b.created_at, u.username,
                   EXISTS(SELECT 1 FROM favorites f WHERE f.buzz_id=b.id AND f.user_id=?) AS favorited,
                   (SELECT COUNT(*) FROM favorites f WHERE f.buzz_id=b.id) AS favorite_count,
                   (SELECT COUNT(*) FROM rebuzzes r WHERE r.buzz_id=b.id) AS rebuzz_count
            FROM buzzes b JOIN users u ON u.id=b.user_id
            ORDER BY (favorite_count + rebuzz_count) DESC, b.id DESC
            LIMIT 100
        """, (user["id"],)).fetchall()
    return jsonify(buzzes=[dict(r) for r in rows])

@app.get("/api/profile")
def api_profile():
    """Current user's profile + their buzzes."""
    user = current_user()
    if not user:
        return jsonify(error="Sign in required."), 401
    with db() as con:
        stats = con.execute("""
            SELECT
                (SELECT COUNT(*) FROM buzzes WHERE user_id=?) AS buzz_count,
                (SELECT COUNT(*) FROM favorites f JOIN buzzes b ON b.id=f.buzz_id WHERE b.user_id=?) AS favorites_received,
                (SELECT COUNT(*) FROM rebuzzes r JOIN buzzes b ON b.id=r.buzz_id WHERE b.user_id=?) AS rebuzzes_received,
                (SELECT COUNT(*) FROM favorites WHERE user_id=?) AS favorites_given,
                (SELECT COUNT(*) FROM rebuzzes WHERE user_id=?) AS rebuzzes_given
        """, (user["id"], user["id"], user["id"], user["id"], user["id"])).fetchone()

        rows = con.execute("""
            SELECT b.id, b.body, b.image_name, b.created_at, u.username,
                   EXISTS(SELECT 1 FROM favorites f WHERE f.buzz_id=b.id AND f.user_id=?) AS favorited,
                   (SELECT COUNT(*) FROM favorites f WHERE f.buzz_id=b.id) AS favorite_count,
                   (SELECT COUNT(*) FROM rebuzzes r WHERE r.buzz_id=b.id) AS rebuzz_count
            FROM buzzes b JOIN users u ON u.id=b.user_id
            WHERE b.user_id = ?
            ORDER BY b.id DESC LIMIT 100
        """, (user["id"], user["id"])).fetchall()

        user_row = con.execute(
            "SELECT username, created_at FROM users WHERE id=?", (user["id"],)
        ).fetchone()

    return jsonify(
        username=user_row["username"],
        joined=user_row["created_at"],
        stats=dict(stats),
        buzzes=[dict(r) for r in rows],
    )

@app.post("/api/buzz")
def api_buzz():
    user = current_user()
    if not user:
        return jsonify(error="Sign in required."), 401
    body = request.form.get("body", "").strip()
    if len(body) > 280:
        return jsonify(error="Buzzes can be up to 280 characters."), 400
    image = None
    try:
        image = save_image(request.files.get("image"))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    if not body and not image:
        return jsonify(error="Write something or attach an image."), 400
    with db() as con:
        con.execute(
            "INSERT INTO buzzes(user_id, body, image_name, created_at) VALUES (?, ?, ?, ?)",
            (user["id"], body, image, datetime.now(timezone.utc).isoformat())
        )
    return jsonify(ok=True), 201

@app.post("/api/buzz/<int:buzz_id>/favorite")
def api_favorite(buzz_id):
    user = current_user()
    if not user:
        return jsonify(error="Sign in required."), 401
    with db() as con:
        exists = con.execute("SELECT 1 FROM buzzes WHERE id=?", (buzz_id,)).fetchone()
        if not exists:
            return jsonify(error="Buzz not found."), 404
        row = con.execute("SELECT 1 FROM favorites WHERE user_id=? AND buzz_id=?", (user["id"], buzz_id)).fetchone()
        if row:
            con.execute("DELETE FROM favorites WHERE user_id=? AND buzz_id=?", (user["id"], buzz_id))
            favorited = False
        else:
            con.execute("INSERT INTO favorites(user_id, buzz_id) VALUES (?, ?)", (user["id"], buzz_id))
            favorited = True
    return jsonify(favorited=favorited)

@app.post("/api/buzz/<int:buzz_id>/rebuzz")
def api_rebuzz(buzz_id):
    user = current_user()
    if not user:
        return jsonify(error="Sign in required."), 401
    with db() as con:
        exists = con.execute("SELECT 1 FROM buzzes WHERE id=?", (buzz_id,)).fetchone()
        if not exists:
            return jsonify(error="Buzz not found."), 404
        try:
            con.execute("INSERT INTO rebuzzes(user_id, buzz_id, created_at) VALUES (?, ?, ?)",
                        (user["id"], buzz_id, datetime.now(timezone.utc).isoformat()))
        except sqlite3.IntegrityError:
            return jsonify(error="You've already rebuzzed this."), 409
    return jsonify(ok=True), 201

@app.get("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)

@app.errorhandler(413)
def too_large(_):
    return jsonify(error="Upload too large. Images must be 5 MB or smaller."), 413

if __name__ == "__main__":
    init_db()
    print("Buzzline is starting at http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)

Default = wsgi.entrypoint(app)
