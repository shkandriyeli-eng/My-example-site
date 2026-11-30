import json
import random
import string
from datetime import datetime
from auth import get_db

def init_social_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clipboard (
                user_id INTEGER PRIMARY KEY,
                content TEXT DEFAULT '',
                updated_at TEXT DEFAULT ''
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS secret_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE NOT NULL,
                content TEXT NOT NULL,
                views_left INTEGER DEFAULT 1
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                username TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS direct_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                sender_name TEXT NOT NULL,
                recipient_id INTEGER NOT NULL,
                recipient_name TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS polls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                creator_name TEXT NOT NULL,
                question TEXT NOT NULL,
                options_json TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS poll_votes (
                poll_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                option_idx INTEGER NOT NULL,
                PRIMARY KEY (poll_id, user_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reporter_name TEXT NOT NULL,
                target_username TEXT NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
    # Inside init_social_db(), add the custom_text column safely:
    cols = [c["name"] for c in conn.execute("PRAGMA table_info(poll_votes)")]
    if "custom_text" not in cols:
        conn.execute("ALTER TABLE poll_votes ADD COLUMN custom_text TEXT DEFAULT ''")

def init_feedback_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS site_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                category TEXT DEFAULT 'Feature',
                message TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

def submit_feedback(username, category, message):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO site_feedback (username, category, message) VALUES (?, ?, ?)",
            (username, category, message.strip())
        )

def get_all_feedback():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM site_feedback ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]

def delete_feedback(feedback_id):
    with get_db() as conn:
        conn.execute("DELETE FROM site_feedback WHERE id = ?", (feedback_id,))

# --- #44 Polls & Voting (Supports "Other: ____" & Changing Votes) ---
def create_poll(creator_name, question, options_list, allow_other=False):
    opts = [o.strip() for o in options_list if o.strip()][:6]
    if not question.strip() or (len(opts) < 2 and not (allow_other and len(opts) >= 1)):
        return False, "Provide a question and at least 2 options."
    if allow_other:
        opts.append("__OTHER__")
    with get_db() as conn:
        conn.execute(
            "INSERT INTO polls (creator_name, question, options_json) VALUES (?, ?, ?)",
            (creator_name, question.strip(), json.dumps(opts))
        )
    return True, None

def vote_poll(poll_id, user_id, option_idx, custom_text=""):
    clean_custom = custom_text.strip()[:80]
    with get_db() as conn:
        conn.execute("""
            INSERT INTO poll_votes (poll_id, user_id, option_idx, custom_text)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(poll_id, user_id) DO UPDATE SET
                option_idx = excluded.option_idx,
                custom_text = excluded.custom_text
        """, (poll_id, user_id, int(option_idx), clean_custom))

def get_polls(user_id):
    with get_db() as conn:
        polls = conn.execute("SELECT * FROM polls ORDER BY id DESC LIMIT 15").fetchall()
        result = []
        for p in polls:
            opts = json.loads(p["options_json"])
            votes = conn.execute("SELECT option_idx, COUNT(*) as cnt FROM poll_votes WHERE poll_id = ? GROUP BY option_idx", (p["id"],)).fetchall()
            counts = {v["option_idx"]: v["cnt"] for v in votes}
            my_vote = conn.execute("SELECT option_idx, custom_text FROM poll_votes WHERE poll_id = ? AND user_id = ?", (p["id"], user_id)).fetchone()
            other_rows = conn.execute("SELECT custom_text FROM poll_votes WHERE poll_id = ? AND custom_text != ''", (p["id"],)).fetchall()
            total = sum(counts.values())
            result.append({
                "id": p["id"],
                "creator": p["creator_name"],
                "question": p["question"],
                "options": [{"idx": i, "text": txt, "is_other": (txt == "__OTHER__"), "votes": counts.get(i, 0)} for i, txt in enumerate(opts)],
                "other_answers": [r["custom_text"] for r in other_rows],
                "total_votes": total,
                "user_vote": my_vote["option_idx"] if my_vote else None,
                "user_custom": my_vote["custom_text"] if my_vote else ""
            })
    return result

# --- #39 Cloud Clipboard ---
def get_clipboard(user_id):
    with get_db() as conn:
        row = conn.execute("SELECT content, updated_at FROM clipboard WHERE user_id = ?", (user_id,)).fetchone()
    return dict(row) if row else {"content": "", "updated_at": "Never"}

def save_clipboard(user_id, content):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_db() as conn:
        conn.execute("""
            INSERT INTO clipboard (user_id, content, updated_at) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET content = excluded.content, updated_at = excluded.updated_at
        """, (user_id, content, now))
    return now

# --- #40 Burn-After-Reading Secret Note ---
def create_secret_note(content, max_views=1):
    code = "".join(random.choices(string.ascii_letters + string.digits, k=8))
    views = max(1, min(100, int(max_views or 1)))
    with get_db() as conn:
        conn.execute("INSERT INTO secret_notes (code, content, views_left) VALUES (?, ?, ?)", (code, content, views))
    return code

def peek_secret_note(code):
    with get_db() as conn:
        row = conn.execute("SELECT views_left FROM secret_notes WHERE code = ?", (code,)).fetchone()
        if not row:
            return None
        return {"views_left": row["views_left"]}

def read_and_burn_secret(code):
    with get_db() as conn:
        row = conn.execute("SELECT id, content, views_left FROM secret_notes WHERE code = ?", (code,)).fetchone()
        if not row:
            return None
        remaining = row["views_left"] - 1
        if remaining <= 0:
            conn.execute("DELETE FROM secret_notes WHERE id = ?", (row["id"],))
        else:
            conn.execute("UPDATE secret_notes SET views_left = ? WHERE id = ?", (remaining, row["id"]))
        return {"content": row["content"], "views_left": max(0, remaining)}
# --- #41 Global Live Chat ---
def post_chat(user_id, username, message):
    clean = message.strip()[:300]
    if not clean:
        return
    now = datetime.now().strftime("%H:%M")
    with get_db() as conn:
        conn.execute(
            "INSERT INTO chat_messages (user_id, username, message, created_at) VALUES (?, ?, ?, ?)",
            (user_id, username, clean, now)
        )

def get_recent_chat(limit=40):
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM chat_messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in reversed(rows)]

def delete_chat_msg(msg_id):
    with get_db() as conn:
        conn.execute("DELETE FROM chat_messages WHERE id = ?", (msg_id,))

# --- #42 Private Direct Messages ---
def send_dm(sender_id, sender_name, recipient_username, message):
    clean = message.strip()[:500]
    if not clean:
        return False, "Message cannot be empty."
    with get_db() as conn:
        target = conn.execute("SELECT id, username FROM users WHERE username = ?", (recipient_username.strip(),)).fetchone()
        if not target:
            return False, "User not found."
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        conn.execute(
            "INSERT INTO direct_messages (sender_id, sender_name, recipient_id, recipient_name, message, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (sender_id, sender_name, target["id"], target["username"], clean, now)
        )
    return True, None

def get_user_dms(user_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM direct_messages WHERE sender_id = ? OR recipient_id = ? ORDER BY id DESC LIMIT 40",
            (user_id, user_id)
        ).fetchall()
    return [dict(r) for r in rows]

# --- #50 User Reports ---
def submit_report(reporter_name, target_username, reason):
    if not target_username.strip() or not reason.strip():
        return False
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    with get_db() as conn:
        conn.execute(
            "INSERT INTO reports (reporter_name, target_username, reason, created_at) VALUES (?, ?, ?, ?)",
            (reporter_name, target_username.strip(), reason.strip()[:300], now)
        )
    return True

def get_all_reports():
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM reports ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]

def dismiss_report(report_id):
    with get_db() as conn:
        conn.execute("DELETE FROM reports WHERE id = ?", (report_id,))
def clear_dummy_chat():
    with get_db() as conn:
        conn.execute("DELETE FROM chat_messages WHERE user_id IN (SELECT id FROM users WHERE is_dummy = 1)")

def clear_old_chat(minutes):
    from datetime import timedelta
    # Keep only the newest N messages or delete by age if timestamped
    keep = max(0, int(minutes))
    with get_db() as conn:
        if keep == 0:
            conn.execute("DELETE FROM chat_messages")
        else:
            conn.execute("""
                DELETE FROM chat_messages WHERE id NOT IN (
                    SELECT id FROM chat_messages ORDER BY id DESC LIMIT ?
                )
            """, (keep,))

def delete_poll(poll_id):
    with get_db() as conn:
        conn.execute("DELETE FROM poll_votes WHERE poll_id = ?", (poll_id,))
        conn.execute("DELETE FROM polls WHERE id = ?", (poll_id,))

def delete_dm(dm_id, user_id):
    with get_db() as conn:
        conn.execute("DELETE FROM direct_messages WHERE id = ? AND (sender_id = ? OR recipient_id = ?)", (dm_id, user_id, user_id))

def get_grouped_dms(user_id):
    msgs = get_user_dms(user_id)
    groups = {}
    for m in msgs:
        partner = m["recipient_name"] if m["sender_id"] == user_id else m["sender_name"]
        groups.setdefault(partner, []).append(m)
    return groups
