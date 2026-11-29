import os
import random
import string
import secrets
import sqlite3
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "users.db")
ph = PasswordHasher()

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE,
                password_hash TEXT NOT NULL,
                is_admin INTEGER DEFAULT 0,
                is_suspended INTEGER DEFAULT 0,
                is_founder INTEGER DEFAULT 0,
                is_dummy INTEGER DEFAULT 0,
                dark_mode INTEGER DEFAULT 0,
                accent_color TEXT DEFAULT '#0969da',
                avatar_color TEXT DEFAULT '#0969da',
                custom_title TEXT DEFAULT '',
                custom_404_url TEXT DEFAULT ''
            )
        """)
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_single_founder ON users(is_founder) WHERE is_founder = 1")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS site_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        conn.execute("INSERT OR IGNORE INTO site_settings (key, value) VALUES ('maintenance_mode', '0')")

        # Safe column migration for existing databases
        cols = [c["name"] for c in conn.execute("PRAGMA table_info(users)")]
        migrations = [
            ("is_admin", "INTEGER DEFAULT 0"),
            ("is_suspended", "INTEGER DEFAULT 0"),
            ("is_founder", "INTEGER DEFAULT 0"),
            ("is_dummy", "INTEGER DEFAULT 0"),
            ("dark_mode", "INTEGER DEFAULT 0"),
            ("accent_color", "TEXT DEFAULT '#0969da'"),
            ("avatar_color", "TEXT DEFAULT '#0969da'"),
            ("custom_title", "TEXT DEFAULT ''"),
            ("custom_404_url", "TEXT DEFAULT ''")
        ]
        for col_name, col_def in migrations:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

def is_maintenance_mode():
    with get_db() as conn:
        row = conn.execute("SELECT value FROM site_settings WHERE key = 'maintenance_mode'").fetchone()
    return row and row["value"] == "1"

def set_maintenance_mode(enabled):
    with get_db() as conn:
        conn.execute("UPDATE site_settings SET value = ? WHERE key = 'maintenance_mode'", ("1" if enabled else "0",))

def signup(username, email, password):
    clean_email = email.strip() if email and email.strip() else None
    hashed = ph.hash(password)
    colors = ["#0969da", "#1a7f37", "#8250df", "#bf3989", "#d97706", "#0e7490"]
    av_color = random.choice(colors)
    try:
        with get_db() as conn:
            conn.execute(
                "INSERT INTO users (username, email, password_hash, avatar_color) VALUES (?, ?, ?, ?)",
                (username.strip(), clean_email, hashed, av_color)
            )
        return True
    except sqlite3.IntegrityError:
        return False

def login(username_or_email, password):
    with get_db() as conn:
        row = conn.execute(
            "SELECT id, password_hash, is_suspended, is_dummy FROM users WHERE username = ? OR (email IS NOT NULL AND email = ?)",
            (username_or_email.strip(), username_or_email.strip())
        ).fetchone()

    if row is None:
        return None, "Invalid username/email or password."
    if row["is_dummy"]:
        return None, "Dummy accounts can only be accessed by Admins/Founder from the dashboard."

    try:
        ph.verify(row["password_hash"], password)
        if row["is_suspended"]:
            return None, "This account has been suspended."
        return row["id"], None
    except VerifyMismatchError:
        return None, "Invalid username/email or password."

def get_user(user_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row:
        is_founder = bool(row["is_founder"])
        is_dummy = bool(row["is_dummy"])
        return {
            "id": row["id"],
            "username": row["username"],
            "email": row["email"] or "",
            "is_founder": is_founder,
            "is_dummy": is_dummy,
            "is_admin": False if is_dummy else (True if is_founder else bool(row["is_admin"])),
            "is_suspended": False if is_founder else bool(row["is_suspended"]),
            "dark_mode": bool(row["dark_mode"]),
            "accent_color": row["accent_color"] or "#0969da",
            "avatar_color": row["avatar_color"] or "#0969da",
            "custom_title": row["custom_title"] or "",
            "custom_404_url": row["custom_404_url"] or ""
        }
    return None
def update_info(user_id, new_username, new_email, custom_404_url=""):
    user = get_user(user_id)
    if not user:
        return False
    clean_email = new_email.strip() if new_email and new_email.strip() else None
    if not user["is_admin"] and not user["is_dummy"] and not clean_email:
        return False
    try:
        with get_db() as conn:
            conn.execute(
                "UPDATE users SET username = ?, email = ?, custom_404_url = ? WHERE id = ?",
                (new_username.strip(), clean_email, custom_404_url.strip(), user_id)
            )
        return True
    except sqlite3.IntegrityError:
        return False

def update_appearance(user_id, dark_mode, accent_color, avatar_color):
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET dark_mode = ?, accent_color = ?, avatar_color = ? WHERE id = ?",
            (1 if dark_mode else 0, accent_color.strip() or "#0969da", avatar_color.strip() or "#0969da", user_id)
        )

def update_password(user_id, current_password, new_password):
    with get_db() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return False
    try:
        ph.verify(row["password_hash"], current_password)
        new_hash = ph.hash(new_password)
        with get_db() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, user_id))
        return True
    except VerifyMismatchError:
        return False

def delete_account(user_id, password):
    user = get_user(user_id)
    if not user or user["is_founder"]:
        return False
    with get_db() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        return False
    try:
        ph.verify(row["password_hash"], password)
        with get_db() as conn:
            conn.execute("DELETE FROM links WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM bundles WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM saved_qrs WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return True
    except VerifyMismatchError:
        return False

# --- Admin, Founder & Dummy Superpowers ---
def get_all_users():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
    return [get_user(r["id"]) for r in rows]

def get_site_analytics():
    with get_db() as conn:
        total_users = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        total_links = conn.execute("SELECT COUNT(*) AS c FROM links").fetchone()["c"]
        total_clicks = conn.execute("SELECT COALESCE(SUM(clicks), 0) AS c FROM links").fetchone()["c"]
        total_chats = conn.execute("SELECT COUNT(*) AS c FROM chat_messages").fetchone()["c"]
    return {
        "total_users": total_users,
        "total_links": total_links,
        "total_clicks": total_clicks,
        "total_chats": total_chats
    }

def set_user_title(target_user_id, title):
    with get_db() as conn:
        conn.execute("UPDATE users SET custom_title = ? WHERE id = ?", (title.strip()[:24], target_user_id))

def create_dummy_users(count=3):
    names = ["alex", "sam", "jordan", "taylor", "casey", "riley", "morgan", "quinn", "avery", "charlie"]
    colors = ["#0969da", "#1a7f37", "#8250df", "#bf3989", "#d97706"]
    unusable_hash = ph.hash(secrets.token_urlsafe(32))
    with get_db() as conn:
        for _ in range(count):
            name = f"dummy_{random.choice(names)}_{random.randint(100, 999)}"
            email = f"{name}@example.test"
            try:
                conn.execute(
                    "INSERT INTO users (username, email, password_hash, is_dummy, avatar_color) VALUES (?, ?, ?, 1, ?)",
                    (name, email, unusable_hash, random.choice(colors))
                )
            except sqlite3.IntegrityError:
                pass

def simulate_dummy_activity():
    sample_urls = ["https://python.org", "https://github.com", "https://wikipedia.org", "https://palletsprojects.com"]
    sample_chats = ["Testing the live chat!", "Hello from a dummy user!", "Anyone up for Tic-Tac-Toe?", "Nice link shortener!"]
    with get_db() as conn:
        dummies = conn.execute("SELECT id, username FROM users WHERE is_dummy = 1").fetchall()
        for d in dummies:
            code = "".join(random.choices(string.ascii_letters + string.digits, k=6))
            conn.execute(
                "INSERT OR IGNORE INTO links (user_id, code, target_url, tag, clicks) VALUES (?, ?, ?, 'DummyTest', ?)",
                (d["id"], code, random.choice(sample_urls), random.randint(1, 25))
            )
            conn.execute(
                "INSERT INTO chat_messages (user_id, username, message, created_at) VALUES (?, ?, ?, '12:00')",
                (d["id"], d["username"], random.choice(sample_chats))
            )
    return len(dummies)

def clear_dummy_users():
    with get_db() as conn:
        dummy_ids = [r["id"] for r in conn.execute("SELECT id FROM users WHERE is_dummy = 1").fetchall()]
        for uid in dummy_ids:
            conn.execute("DELETE FROM links WHERE user_id = ?", (uid,))
            conn.execute("DELETE FROM bundles WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM users WHERE is_dummy = 1")
    return dummy_ids

def admin_toggle_role(actor, target_user_id):
    target = get_user(target_user_id)
    if not target or target["is_founder"] or target["is_dummy"] or target["id"] == actor["id"]:
        return False, "Cannot modify Founder, dummy, or your own role."
    if not actor["is_founder"]:
        return False, "Only the Founder can promote or demote Admins."
    with get_db() as conn:
        conn.execute("UPDATE users SET is_admin = CASE WHEN is_admin = 1 THEN 0 ELSE 1 END WHERE id = ?", (target_user_id,))
    return True, None

def admin_toggle_suspend(actor, target_user_id):
    target = get_user(target_user_id)
    if not target or target["is_founder"] or target["id"] == actor["id"]:
        return False, "Cannot suspend the Founder or yourself."
    if target["is_admin"] and not actor["is_founder"]:
        return False, "Only the Founder can suspend an Admin."
    with get_db() as conn:
        conn.execute("UPDATE users SET is_suspended = CASE WHEN is_suspended = 1 THEN 0 ELSE 1 END WHERE id = ?", (target_user_id,))
    return True, None

def admin_delete_user(actor, target_user_id):
    target = get_user(target_user_id)
    if not target or target["is_founder"] or target["id"] == actor["id"]:
        return False, "Cannot delete the Founder or yourself."
    if target["is_admin"] and not actor["is_founder"]:
        return False, "Only the Founder can delete an Admin."
    with get_db() as conn:
        conn.execute("DELETE FROM links WHERE user_id = ?", (target_user_id,))
        conn.execute("DELETE FROM bundles WHERE user_id = ?", (target_user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (target_user_id,))
    return True, None
