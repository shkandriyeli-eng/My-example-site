import io
import json
import random
import string
import zipfile
from datetime import datetime
import qrcode
from PIL import Image, ImageDraw
from auth import get_db

def init_links_qr_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                code TEXT UNIQUE NOT NULL,
                target_url TEXT NOT NULL,
                tag TEXT DEFAULT 'General',
                pin TEXT DEFAULT '',
                expires_at TEXT DEFAULT '',
                max_clicks INTEGER DEFAULT 0,
                show_preview INTEGER DEFAULT 0,
                clicks INTEGER DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS bundles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                code TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                links_json TEXT NOT NULL,
                clicks INTEGER DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS saved_qrs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                label TEXT NOT NULL,
                payload TEXT NOT NULL,
                fg_color TEXT DEFAULT '#000000',
                bg_color TEXT DEFAULT '#ffffff',
                logo_text TEXT DEFAULT ''
            )
        """)
        # Migrate older links table safely if columns are missing
        cols = [c["name"] for c in conn.execute("PRAGMA table_info(links)")]
        migrations = [
            ("tag", "TEXT DEFAULT 'General'"),
            ("pin", "TEXT DEFAULT ''"),
            ("expires_at", "TEXT DEFAULT ''"),
            ("max_clicks", "INTEGER DEFAULT 0"),
            ("show_preview", "INTEGER DEFAULT 0")
        ]
        for col_name, col_def in migrations:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE links ADD COLUMN {col_name} {col_def}")

def _gen_code(length=6):
    return "".join(random.choices(string.ascii_letters + string.digits, k=length))

def create_link(user_id, target_url, custom_code="", tag="General", pin="", expires_at="", max_clicks=0, show_preview=0):
    clean_url = target_url.strip()
    if not clean_url.startswith(("http://", "https://")):
        clean_url = "https://" + clean_url

    code = custom_code.strip() or _gen_code()
    reserved = {"login", "signup", "dashboard", "logout", "api", "admin", "s", "b", "secret"}
    if code.lower() in reserved or not code.isalnum():
        return None, "Invalid or reserved code (letters/numbers only)."

    try:
        with get_db() as conn:
            conn.execute(
                """INSERT INTO links (user_id, code, target_url, tag, pin, expires_at, max_clicks, show_preview)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, code, clean_url, tag.strip() or "General", pin.strip(), expires_at.strip(), int(max_clicks or 0), int(bool(show_preview)))
            )
        return code, None
    except Exception:
        return None, "Short code already taken."

def create_bulk_links(user_id, urls_text, tag="Bulk", make_bundle=False, bundle_title="Link Bundle"):
    lines = [line.strip() for line in urls_text.splitlines() if line.strip()]
    created = []
    for line in lines[:25]:
        code, err = create_link(user_id, line, tag=tag)
        if code:
            url = line if line.startswith(("http://", "https://")) else "https://" + line
            created.append({"code": code, "url": url})

    bundle_code = None
    if make_bundle and created:
        bundle_code = _gen_code(6)
        with get_db() as conn:
            conn.execute(
                "INSERT INTO bundles (user_id, code, title, links_json) VALUES (?, ?, ?, ?)",
                (user_id, bundle_code, bundle_title.strip() or "Link Bundle", json.dumps(created))
            )
    return created, bundle_code
def get_user_links(user_id):
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM links WHERE user_id = ? ORDER BY id DESC", (user_id,)).fetchall()
    return [dict(r) for r in rows]

def get_all_links_admin():
    with get_db() as conn:
        rows = conn.execute("""
            SELECT links.*, users.username FROM links
            JOIN users ON links.user_id = users.id
            ORDER BY links.id DESC
        """).fetchall()
    return [dict(r) for r in rows]

def get_user_bundles(user_id):
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM bundles WHERE user_id = ? ORDER BY id DESC", (user_id,)).fetchall()
    res = []
    for r in rows:
        d = dict(r)
        d["items"] = json.loads(d["links_json"])
        res.append(d)
    return res

def get_bundle_by_code(code):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM bundles WHERE code = ?", (code,)).fetchone()
        if not row:
            return None
        conn.execute("UPDATE bundles SET clicks = clicks + 1 WHERE id = ?", (row["id"],))
        d = dict(row)
        d["items"] = json.loads(d["links_json"])
        return d

def delete_link_by_id(link_id, user_id=None, is_admin=False):
    with get_db() as conn:
        if is_admin:
            conn.execute("DELETE FROM links WHERE id = ?", (link_id,))
        else:
            conn.execute("DELETE FROM links WHERE id = ? AND user_id = ?", (link_id, user_id))

def delete_bundle_by_id(bundle_id, user_id):
    with get_db() as conn:
        conn.execute("DELETE FROM bundles WHERE id = ? AND user_id = ?", (bundle_id, user_id))

def lookup_link(code):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM links WHERE code = ?", (code,)).fetchone()
    if not row:
        return None, "not_found"
    link = dict(row)
    if link["expires_at"]:
        try:
            exp = datetime.fromisoformat(link["expires_at"])
            if datetime.now() > exp:
                return link, "expired"
        except ValueError:
            pass
    if link["max_clicks"] > 0 and link["clicks"] >= link["max_clicks"]:
        return link, "expired"
    return link, "ok"

def increment_link_click(link_id):
    with get_db() as conn:
        conn.execute("UPDATE links SET clicks = clicks + 1 WHERE id = ?", (link_id,))

# --- QR Generation & Saved QRs ---
def build_qr_png(data, fg="#000000", bg="#ffffff", logo_text=""):
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_H, box_size=8, border=3)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color=fg, back_color=bg).convert("RGB")

    if logo_text.strip():
        draw = ImageDraw.Draw(img)
        w, h = img.size
        box_w, box_h = int(w * 0.28), int(h * 0.16)
        x0, y0 = (w - box_w) // 2, (h - box_h) // 2
        draw.rectangle([x0, y0, x0 + box_w, y0 + box_h], fill=bg, outline=fg, width=2)
        draw.text((x0 + 8, y0 + box_h // 3), logo_text.strip()[:8], fill=fg)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf

def save_qr_preset(user_id, label, payload, fg, bg, logo_text):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO saved_qrs (user_id, label, payload, fg_color, bg_color, logo_text) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, label.strip() or "My QR", payload.strip(), fg, bg, logo_text.strip())
        )

def get_saved_qrs(user_id):
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM saved_qrs WHERE user_id = ? ORDER BY id DESC", (user_id,)).fetchall()
    return [dict(r) for r in rows]

def delete_saved_qr(qr_id, user_id):
    with get_db() as conn:
        conn.execute("DELETE FROM saved_qrs WHERE id = ? AND user_id = ?", (qr_id, user_id))

def build_batch_qr_zip(codes, host_url):
    mem_zip = io.BytesIO()
    with zipfile.ZipFile(mem_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for code in codes:
            clean = code.strip()
            if clean:
                png_buf = build_qr_png(f"{host_url}s/{clean}")
                zf.writestr(f"qr_{clean}.png", png_buf.read())
    mem_zip.seek(0)
    return mem_zip
