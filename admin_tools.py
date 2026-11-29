import random
import string
import secrets
import sqlite3
from auth import get_db, get_user, ph

# --- Admin, Founder & Dummy Functions ---
def get_all_users():
    with get_db() as conn:
        rows = conn.execute("SELECT id, username, email, is_admin, is_suspended, is_founder, is_dummy FROM users").fetchall()
    return [
        {
            "id": r["id"],
            "username": r["username"],
            "email": r["email"] or "—",
            "is_founder": bool(r["is_founder"]),
            "is_dummy": bool(r["is_dummy"]),
            "is_admin": False if r["is_dummy"] else (True if r["is_founder"] else bool(r["is_admin"])),
            "is_suspended": False if r["is_founder"] else bool(r["is_suspended"])
        }
        for r in rows
    ]

def create_dummy_users(count=3):
    names = ["alex", "sam", "jordan", "taylor", "casey", "riley", "morgan", "quinn", "avery", "charlie"]
    unusable_hash = ph.hash(secrets.token_urlsafe(32))
    created = 0
    with get_db() as conn:
        for _ in range(count):
            name = f"dummy_{random.choice(names)}_{random.randint(100, 999)}"
            email = f"{name}@example.test"
            try:
                conn.execute(
                    "INSERT INTO users (username, email, password_hash, is_admin, is_suspended, is_founder, is_dummy) VALUES (?, ?, ?, 0, 0, 0, 1)",
                    (name, email, unusable_hash)
                )
                created += 1
            except sqlite3.IntegrityError:
                pass
    return created

def clear_dummy_users():
    with get_db() as conn:
        dummy_ids = [r["id"] for r in conn.execute("SELECT id FROM users WHERE is_dummy = 1").fetchall()]
        for uid in dummy_ids:
            conn.execute("DELETE FROM links WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM users WHERE is_dummy = 1")
    return dummy_ids

def admin_toggle_role(actor, target_user_id):
    target = get_user(target_user_id)
    if not target or target["is_founder"] or target["is_dummy"] or target["id"] == actor["id"]:
        return False, "Cannot promote dummy accounts or modify Founder/your own role."
    if not actor["is_founder"]:
        return False, "Only the Founder can promote or demote Admins."
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET is_admin = CASE WHEN is_admin = 1 THEN 0 ELSE 1 END WHERE id = ? AND is_founder = 0 AND is_dummy = 0",
            (target_user_id,)
        )
    return True, None

def admin_toggle_suspend(actor, target_user_id):
    target = get_user(target_user_id)
    if not target or target["is_founder"] or target["id"] == actor["id"]:
        return False, "Cannot suspend the Founder or yourself."
    if target["is_admin"] and not actor["is_founder"]:
        return False, "Only the Founder can suspend an Admin."
    with get_db() as conn:
        conn.execute(
            "UPDATE users SET is_suspended = CASE WHEN is_suspended = 1 THEN 0 ELSE 1 END WHERE id = ? AND is_founder = 0",
            (target_user_id,)
        )
    return True, None

def admin_delete_user(actor, target_user_id):
    target = get_user(target_user_id)
    if not target or target["is_founder"] or target["id"] == actor["id"]:
        return False, "Cannot delete the Founder or yourself."
    if target["is_admin"] and not actor["is_founder"]:
        return False, "Only the Founder can delete an Admin."
    with get_db() as conn:
        conn.execute("DELETE FROM links WHERE user_id = ?", (target_user_id,))
        conn.execute("DELETE FROM users WHERE id = ? AND is_founder = 0", (target_user_id,))
    return True, None

# --- Link Shortener Functions ---
def create_short_link(user_id, target_url, custom_code=""):
    clean_url = target_url.strip()
    if not clean_url.startswith(("http://", "https://")):
        clean_url = "https://" + clean_url
    code = custom_code.strip() or "".join(random.choices(string.ascii_letters + string.digits, k=6))
    reserved = {"login", "signup", "dashboard", "logout", "api", "admin", "update-info", "update-password", "delete-account"}
    if code.lower() in reserved or not code.isalnum():
        return None, "Invalid or reserved custom code (letters and numbers only)."
    try:
        with get_db() as conn:
            conn.execute("INSERT INTO links (user_id, code, target_url) VALUES (?, ?, ?)", (user_id, code, clean_url))
        return code, None
    except sqlite3.IntegrityError:
        return None, "That custom short code is already taken."

def get_user_links(user_id):
    with get_db() as conn:
        rows = conn.execute("SELECT id, code, target_url, clicks FROM links WHERE user_id = ? ORDER BY id DESC", (user_id,)).fetchall()
    return [dict(r) for r in rows]

def resolve_and_count_link(code):
    with get_db() as conn:
        row = conn.execute("SELECT id, target_url FROM links WHERE code = ?", (code,)).fetchone()
        if not row:
            return None
        conn.execute("UPDATE links SET clicks = clicks + 1 WHERE id = ?", (row["id"],))
        return row["target_url"]

def delete_link(link_id, user_id):
    with get_db() as conn:
        conn.execute("DELETE FROM links WHERE id = ? AND user_id = ?", (link_id, user_id))
