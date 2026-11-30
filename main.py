import chess_engine
import json
import secrets
from flask import Flask, request, render_template, redirect, jsonify, send_file, make_response
import auth
import links_qr
import social_tools
import games_dev
import os

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_CODE")

auth.init_db()
links_qr.init_links_qr_db()
social_tools.init_social_db()
social_tools.init_feedback_db()
games_dev.init_games_db()
chess_engine.init_chess_db()

ACTIVE_TABS = {}

@app.before_request
def block_guest_writes():
    token = request.args.get("t") or request.form.get("t")
    if token == "guest":
        restricted_prefixes = (
            "/api/links/", "/api/bundles/", "/api/qr/save", "/api/qr/delete",
            "/api/clipboard", "/api/secret/", "/api/chat/", "/api/dm/",
            "/api/polls/", "/api/report", "/api/games/ttt/", "/api/chess/",
            "/api/appearance", "/update-", "/delete-account", "/export-data", "/import-data"
        )
        if request.path.startswith(restricted_prefixes):
            return jsonify({"ok": False, "error": "Please sign up or log in to use this feature!"}), 403

def get_current_user():
    token = request.args.get("t") or request.form.get("t")
    if token == "guest":
        if auth.is_maintenance_mode():
            return None, None
        return {
            "id": 0,
            "username": "Guest",
            "email": "",
            "is_founder": False,
            "is_dummy": False,
            "is_admin": False,
            "is_suspended": False,
            "is_guest": True,
            "dark_mode": False,
            "accent_color": "#0969da",
            "avatar_color": "#6e7781",
            "custom_title": "Guest",
            "custom_404_url": ""
        }, "guest"

    if not token or token not in ACTIVE_TABS:
        return None, None
    user = auth.get_user(ACTIVE_TABS[token])
    if not user or user["is_suspended"]:
        ACTIVE_TABS.pop(token, None)
        return None, None
    if auth.is_maintenance_mode() and not user["is_admin"]:
        return None, None
    user["is_guest"] = False
    return user, token

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if auth.is_maintenance_mode():
        return "Site is currently in Maintenance Mode. Please check back soon.", 503
    if request.method == "POST":
        username = request.form["Username"]
        email = request.form.get("Email", "")
        password = request.form["Password"]
        if auth.signup(username, email, password):
            return redirect("/login")
        return "Username or email already exists.", 400
    return render_template("signup.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user_input = request.form["UsernameEmail"]
        password = request.form["Password"]
        user_id, error_msg = auth.login(user_input, password)
        if user_id:
            u = auth.get_user(user_id)
            if auth.is_maintenance_mode() and not u["is_admin"]:
                return "Site is currently in Maintenance Mode (Admins/Founder only).", 503
            token = secrets.token_urlsafe(24)
            ACTIVE_TABS[token] = user_id
            return redirect(f"/dashboard?t={token}")
        return error_msg, 401
    return render_template("login.html")

@app.route("/guest")
def guest_login():
    if auth.is_maintenance_mode():
        return "Site is currently in Maintenance Mode.", 503
    return redirect("/dashboard?t=guest&tab=qr")

@app.route("/dashboard")
def dashboard():
    user, token = get_current_user()
    if not user:
        return redirect("/login")

    is_guest = user.get("is_guest", False)
    data = {
        "user": user,
        "token": token,
        "links": [] if is_guest else links_qr.get_user_links(user["id"]),
        "bundles": [] if is_guest else links_qr.get_user_bundles(user["id"]),
        "saved_qrs": [] if is_guest else links_qr.get_saved_qrs(user["id"]),
        "clipboard": {"content": "", "updated_at": "Sign up to sync"} if is_guest else social_tools.get_clipboard(user["id"]),
        "chess_games": [] if is_guest else chess_engine.get_user_chess_games(user["username"]),
        "chess_ratings": {"standard": {"elo": 100, "wins": 0, "losses": 0}} if is_guest else chess_engine.get_player_ratings_all(user["username"]),
        "chess_variant_view": request.args.get("cv", "standard"),
        "chess_lb": chess_engine.get_chess_leaderboard(request.args.get("cv", "standard")),
        "chat": social_tools.get_recent_chat(),
        "dms": [] if is_guest else social_tools.get_user_dms(user["id"]),
        "feedback_list": social_tools.get_all_feedback() if user["is_founder"] else [],
        "polls": social_tools.get_polls(0 if is_guest else user["id"]),
        "reaction_lb": games_dev.get_reaction_leaderboard(),
        "ttt_games": [] if is_guest else games_dev.get_user_ttt_games(user["username"]),
        "wordle": {"streak": 0, "solved_today": False} if is_guest else games_dev.get_wordle_status(user["id"]),
        "wordle_target": games_dev.get_daily_word(),
        "all_users": auth.get_all_users() if user["is_admin"] else [],
        "all_links": links_qr.get_all_links_admin() if user["is_admin"] else [],
        "reports": social_tools.get_all_reports() if user["is_admin"] else [],
        "analytics": auth.get_site_analytics() if user["is_admin"] else {},
        "maintenance": auth.is_maintenance_mode(),
        "msg": request.args.get("msg", ""),
        "err": request.args.get("err", ""),
        "tab": request.args.get("tab", "qr" if is_guest else "links"),
        "dm_groups": {} if is_guest else social_tools.get_grouped_dms(user["id"]),
        "snake_lb": games_dev.get_snake_leaderboard(),
    }

    return render_template("dashboard.html", **data)

# --- Profile, Appearance & Data Export (#81, #82, #83, #85) ---
@app.route("/update-info", methods=["POST"])
def update_info():
    user, token = get_current_user()
    if not user:
        return redirect("/login")
    if auth.update_info(user["id"], request.form["Username"], request.form.get("Email", ""), request.form.get("Custom404", "")):
        return redirect(f"/dashboard?t={token}&tab=profile&msg=Profile+updated")
    return redirect(f"/dashboard?t={token}&tab=profile&err=Username+or+email+invalid+or+taken")

@app.route("/api/appearance", methods=["POST"])
def api_appearance():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    dark = request.form.get("dark_mode") == "1"
    auth.update_appearance(user["id"], dark, request.form.get("accent_color", "#0969da"), request.form.get("avatar_color", "#0969da"))
    return jsonify({"ok": True})

@app.route("/export-data")
def export_data():
    user, _ = get_current_user()
    if not user:
        return redirect("/login")
    payload = {
        "profile": user,
        "links": links_qr.get_user_links(user["id"]),
        "bundles": links_qr.get_user_bundles(user["id"]),
        "saved_qrs": links_qr.get_saved_qrs(user["id"]),
        "clipboard": social_tools.get_clipboard(user["id"])
    }
    resp = make_response(json.dumps(payload, indent=2))
    resp.headers["Content-Disposition"] = f"attachment; filename={user['username']}_export.json"
    resp.headers["Content-Type"] = "application/json"
    return resp

@app.route("/update-password", methods=["POST"])
def update_password():
    user, token = get_current_user()
    if not user:
        return redirect("/login")
    if auth.update_password(user["id"], request.form["CurrentPassword"], request.form["NewPassword"]):
        return redirect(f"/dashboard?t={token}&tab=profile&msg=Password+changed")
    return redirect(f"/dashboard?t={token}&tab=profile&err=Current+password+is+incorrect")

@app.route("/logout", methods=["POST"])
def logout():
    token = request.form.get("t")
    if token:
        ACTIVE_TABS.pop(token, None)
    return redirect("/")

@app.route("/delete-account", methods=["POST"])
def delete_account():
    user, token = get_current_user()
    if not user or user["is_founder"]:
        return redirect(f"/dashboard?t={token}&tab=profile&err=Cannot+delete+Founder+account")
    if auth.delete_account(user["id"], request.form["ConfirmDeletePassword"]):
        ACTIVE_TABS.pop(token, None)
        return redirect("/")
    return redirect(f"/dashboard?t={token}&tab=profile&err=Incorrect+password")
# --- Links, Bundles & QR Studio Routes (#1-#19) ---
@app.route("/api/links/create", methods=["POST"])
def api_create_link():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False, "error": "Not logged in"}), 401
    code, err = links_qr.create_link(
        user["id"],
        request.form.get("target_url", ""),
        request.form.get("custom_code", ""),
        request.form.get("tag", "General"),
        request.form.get("pin", ""),
        request.form.get("expires_at", ""),
        request.form.get("max_clicks", 0),
        1 if request.form.get("show_preview") == "1" else 0
    )
    if err:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "code": code})

@app.route("/api/links/bulk", methods=["POST"])
def api_bulk_links():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False, "error": "Not logged in"}), 401
    created, bundle_code = links_qr.create_bulk_links(
        user["id"],
        request.form.get("urls_text", ""),
        request.form.get("tag", "Bulk"),
        request.form.get("make_bundle") == "1",
        request.form.get("bundle_title", "My Link Bundle")
    )
    return jsonify({"ok": True, "count": len(created), "bundle_code": bundle_code})

@app.route("/api/links/delete/<int:link_id>", methods=["POST"])
def api_delete_link(link_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    links_qr.delete_link_by_id(link_id, user["id"], is_admin=user["is_admin"])
    return jsonify({"ok": True})

@app.route("/api/bundles/delete/<int:bundle_id>", methods=["POST"])
def api_delete_bundle(bundle_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    links_qr.delete_bundle_by_id(bundle_id, user["id"])
    return jsonify({"ok": True})

@app.route("/b/<code>")
def view_bundle(code):
    bundle = links_qr.get_bundle_by_code(code)
    if not bundle:
        return render_template("link_preview.html", mode="error", message="Link bundle not found."), 404
    return render_template("bundle.html", bundle=bundle)

@app.route("/s/<code>", methods=["GET", "POST"])
def resolve_short(code):
    link, status = links_qr.lookup_link(code)
    if status == "not_found":
        return render_template("link_preview.html", mode="error", message="That short link does not exist."), 404

    owner = auth.get_user(link["user_id"])
    if status == "expired":
        if owner and owner["custom_404_url"]:
            return redirect(owner["custom_404_url"])
        return render_template("link_preview.html", mode="error", message="This link has expired or reached its click limit."), 410

    if link["pin"]:
        if request.method == "GET":
            return render_template("link_preview.html", mode="pin", err="")
        if request.form.get("pin", "") != link["pin"]:
            return render_template("link_preview.html", mode="pin", err="Incorrect PIN.")

    # GET requests show the preview gate (stops background preview bots)
    # Note: If you only want this gate on links with max_clicks or show_preview,
    # change the line below to: if request.method == "GET" and (link["show_preview"] or link["max_clicks"] > 0):
    if request.method == "GET":
        return render_template("link_preview.html", mode="preview", link=link)

    # POST request: Human clicked "Continue to Site"
    links_qr.increment_link_click(link["id"])
    return redirect(link["target_url"])

@app.route("/api/qr")
def api_qr():
    buf = links_qr.build_qr_png(
        request.args.get("data", "").strip() or request.host_url,
        request.args.get("fg", "#000000"),
        request.args.get("bg", "#ffffff"),
        request.args.get("logo", "")
    )
    return send_file(buf, mimetype="image/png")

@app.route("/api/qr/save", methods=["POST"])
def api_save_qr():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    links_qr.save_qr_preset(user["id"], request.form.get("label", ""), request.form.get("payload", ""), request.form.get("fg", "#000000"), request.form.get("bg", "#ffffff"), request.form.get("logo", ""))
    return jsonify({"ok": True})

@app.route("/api/qr/delete/<int:qr_id>", methods=["POST"])
def api_delete_qr(qr_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    links_qr.delete_saved_qr(qr_id, user["id"])
    return jsonify({"ok": True})

@app.route("/api/qr/batch-zip")
def api_batch_qr_zip():
    user, _ = get_current_user()
    if not user:
        return redirect("/login")
    codes = request.args.get("codes", "").split(",")
    zip_buf = links_qr.build_batch_qr_zip(codes, request.host_url)
    return send_file(zip_buf, mimetype="application/zip", as_attachment=True, download_name="qr_codes.zip")
# --- Social, Clipboard & Secret Notes (#39-#50) ---
@app.route("/api/clipboard", methods=["POST"])
def api_clipboard():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    ts = social_tools.save_clipboard(user["id"], request.form.get("content", ""))
    return jsonify({"ok": True, "updated_at": ts})

@app.route("/api/secret/create", methods=["POST"])
def api_create_secret():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    content = request.form.get("content", "").strip()
    if not content:
        return jsonify({"ok": False, "error": "Note cannot be empty"}), 400
    code = social_tools.create_secret_note(content, request.form.get("max_views", 1))
    return jsonify({"ok": True, "url": f"{request.host_url}secret/{code}"})

@app.route("/secret/<code>", methods=["GET", "POST"])
def view_secret_note(code):
    if request.method == "GET":
        note_meta = social_tools.peek_secret_note(code)
        return render_template("secret.html", mode="reveal", note=note_meta)

    # POST request: Human clicked "Click to Reveal Secret"
    note = social_tools.read_and_burn_secret(code)
    return render_template("secret.html", mode="view", note=note)

@app.route("/api/chat/post", methods=["POST"])
def api_chat_post():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    social_tools.post_chat(user["id"], user["username"], request.form.get("message", ""))
    return jsonify({"ok": True})

@app.route("/api/chat/delete/<int:msg_id>", methods=["POST"])
def api_chat_delete(msg_id):
    user, _ = get_current_user()
    if not user or not user["is_admin"]:
        return jsonify({"ok": False}), 403
    social_tools.delete_chat_msg(msg_id)
    return jsonify({"ok": True})

@app.route("/api/dm/send", methods=["POST"])
def api_dm_send():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    ok, err = social_tools.send_dm(user["id"], user["username"], request.form.get("recipient", ""), request.form.get("message", ""))
    return jsonify({"ok": ok, "error": err})

@app.route("/api/polls/create", methods=["POST"])
def api_poll_create():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    allow_other = request.form.get("allow_other") == "1"
    ok, err = social_tools.create_poll(user["username"], request.form.get("question", ""), request.form.get("options", "").splitlines(), allow_other)
    return jsonify({"ok": ok, "error": err})

@app.route("/api/polls/vote/<int:poll_id>", methods=["POST"])
def api_poll_vote(poll_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    social_tools.vote_poll(poll_id, user["id"], request.form.get("option_idx", 0), request.form.get("custom_text", ""))
    return jsonify({"ok": True})

@app.route("/api/report", methods=["POST"])
def api_report():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    ok = social_tools.submit_report(user["username"], request.form.get("target", ""), request.form.get("reason", ""))
    return jsonify({"ok": ok})

# --- Games & Admin Superpowers (#52-#54, #91-#99) ---
@app.route("/api/games/reaction", methods=["POST"])
def api_reaction():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    games_dev.record_reaction_score(user["id"], user["username"], request.form.get("ms", 9999))
    return jsonify({"ok": True})

@app.route("/api/games/ttt/create", methods=["POST"])
def api_ttt_create():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    ok, err = games_dev.create_ttt_game(user["username"], request.form.get("opponent", ""), request.form.get("mode", "classic"))
    return jsonify({"ok": ok, "error": err})

@app.route("/api/games/ttt/move/<int:game_id>", methods=["POST"])
def api_ttt_move(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    ok = games_dev.make_ttt_move(game_id, user["username"], request.form.get("cell", -1))
    return jsonify({"ok": ok})

@app.route("/api/games/wordle/win", methods=["POST"])
def api_wordle_win():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    streak = games_dev.record_wordle_win(user["id"])
    return jsonify({"ok": True, "streak": streak})

@app.route("/admin/login-dummy/<int:target_id>")
def admin_login_dummy(target_id):
    user, _ = get_current_user()
    if not user or not user["is_admin"]:
        return "Access denied.", 403
    target = auth.get_user(target_id)
    if not target or not target["is_dummy"] or target["is_suspended"]:
        return "Invalid or suspended dummy user.", 400
    tok = secrets.token_urlsafe(24)
    ACTIVE_TABS[tok] = target["id"]
    return redirect(f"/dashboard?t={tok}")

@app.route("/admin/backup-db")
def admin_backup_db():
    user, _ = get_current_user()
    if not user or not user["is_founder"]:
        return "Founder only.", 403
    return send_file(auth.DB_PATH, as_attachment=True, download_name="users_backup.db")

@app.route("/api/admin/<action>", methods=["POST"])
@app.route("/api/admin/<action>/<int:target_id>", methods=["POST"])
def api_admin_actions(action, target_id=None):
    user, _ = get_current_user()
    if not user or not user["is_admin"]:
        return jsonify({"ok": False, "error": "Access denied"}), 403

    if action == "create-dummies":
        auth.create_dummy_users(3)
    elif action == "simulate-dummies":
        auth.simulate_dummy_activity()
    elif action == "clear-dummies":
        deleted = set(auth.clear_dummy_users())
        for tok, uid in list(ACTIVE_TABS.items()):
            if uid in deleted:
                ACTIVE_TABS.pop(tok, None)
    elif action == "toggle-admin":
        ok, err = auth.admin_toggle_role(user, target_id)
        if not ok:
            return jsonify({"ok": False, "error": err}), 403
    elif action == "toggle-suspend":
        ok, err = auth.admin_toggle_suspend(user, target_id)
        if not ok:
            return jsonify({"ok": False, "error": err}), 403
        if auth.get_user(target_id)["is_suspended"]:
            for tok, uid in list(ACTIVE_TABS.items()):
                if uid == target_id:
                    ACTIVE_TABS.pop(tok, None)
    elif action == "delete":
        ok, err = auth.admin_delete_user(user, target_id)
        if not ok:
            return jsonify({"ok": False, "error": err}), 403
        for tok, uid in list(ACTIVE_TABS.items()):
            if uid == target_id:
                ACTIVE_TABS.pop(tok, None)
    elif action == "set-title":
        auth.set_user_title(target_id, request.form.get("title", ""))
    elif action == "dismiss-report":
        social_tools.dismiss_report(target_id)
    elif action == "maintenance" and user["is_founder"]:
        auth.set_maintenance_mode(not auth.is_maintenance_mode())
    return jsonify({"ok": True})

@app.route("/api/feedback/submit", methods=["POST"])
def api_submit_feedback():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False, "error": "Not logged in"}), 401
    msg = request.form.get("message", "").strip()
    if not msg:
        return jsonify({"ok": False, "error": "Message cannot be empty"}), 400
    social_tools.submit_feedback(user["username"], request.form.get("category", "Feature"), msg)
    return jsonify({"ok": True})

@app.route("/api/admin/feedback/delete/<int:fid>", methods=["POST"])
def api_delete_feedback(fid):
    user, _ = get_current_user()
    if not user or not user["is_founder"]:
        return jsonify({"ok": False, "error": "Founder access required"}), 403
    social_tools.delete_feedback(fid)
    return jsonify({"ok": True})

@app.route("/import-data", methods=["POST"])
def import_data():
    user, token = get_current_user()
    if not user:
        return redirect("/login")
    file = request.files.get("json_file")
    if not file:
        return redirect(f"/dashboard?t={token}&tab=profile&err=No+file+selected")
    try:
        payload = json.loads(file.read().decode("utf-8"))
        prof = payload.get("profile", {})
        auth.update_appearance(user["id"], prof.get("dark_mode", False), prof.get("accent_color", "#0969da"), prof.get("avatar_color", "#0969da"))
        if "clipboard" in payload:
            social_tools.save_clipboard(user["id"], payload["clipboard"].get("content", ""))
        for l in payload.get("links", []):
            links_qr.create_link(user["id"], l.get("target_url", ""), l.get("code", ""), l.get("tag", "Imported"), l.get("pin", ""), l.get("expires_at", ""), l.get("max_clicks", 0), l.get("show_preview", 0))
        for q in payload.get("saved_qrs", []):
            links_qr.save_qr_preset(user["id"], q.get("label", "Imported QR"), q.get("payload", ""), q.get("fg_color", "#000000"), q.get("bg_color", "#ffffff"), q.get("logo_text", ""))
        return redirect(f"/dashboard?t={token}&tab=profile&msg=Account+data+imported")
    except Exception:
        return redirect(f"/dashboard?t={token}&tab=profile&err=Invalid+JSON+backup+file")

@app.route("/api/chat/clear-dummies", methods=["POST"])
def api_chat_clear_dummies():
    user, _ = get_current_user()
    if not user or not user["is_admin"]:
        return jsonify({"ok": False}), 403
    social_tools.clear_dummy_chat()
    return jsonify({"ok": True})

@app.route("/api/chat/clear-old", methods=["POST"])
def api_chat_clear_old():
    user, _ = get_current_user()
    if not user or not user["is_admin"]:
        return jsonify({"ok": False}), 403
    social_tools.clear_old_chat(request.form.get("keep", 10))
    return jsonify({"ok": True})

@app.route("/api/polls/delete/<int:poll_id>", methods=["POST"])
def api_poll_delete(poll_id):
    user, _ = get_current_user()
    if not user or not user["is_admin"]:
        return jsonify({"ok": False}), 403
    social_tools.delete_poll(poll_id)
    return jsonify({"ok": True})

@app.route("/api/dm/delete/<int:dm_id>", methods=["POST"])
def api_dm_delete(dm_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    social_tools.delete_dm(dm_id, user["id"])
    return jsonify({"ok": True})

@app.route("/api/games/ttt/live-move/<int:game_id>", methods=["POST"])
def api_ttt_live_move(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    res = games_dev.make_ttt_move_live(game_id, user["username"], request.form.get("cell", -1), request.form.get("from_cell", ""))
    if not res:
        return jsonify({"ok": False})
    return jsonify({"ok": True, **res})

@app.route("/api/games/ttt/forfeit/<int:game_id>", methods=["POST"])
def api_ttt_forfeit(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    winner = games_dev.forfeit_ttt_game(game_id, user["username"])
    return jsonify({"ok": bool(winner), "winner": winner})

@app.route("/api/games/ttt/delete/<int:game_id>", methods=["POST"])
def api_ttt_delete(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    games_dev.delete_ttt_game(game_id, user["username"])
    return jsonify({"ok": True})

@app.route("/api/games/snake", methods=["POST"])
def api_snake_score():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    games_dev.record_snake_score(user["id"], user["username"], request.form.get("score", 0))
    return jsonify({"ok": True})

# --- Chess Pro Routes (Legal Dots, Delayed Bot, ELO & Step-by-Step Review) ---
@app.route("/api/chess/create", methods=["POST"])
def api_chess_create():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False, "error": "Not logged in"}), 401
    gid, err = chess_engine.create_chess_game(
        user["username"],
        request.form.get("opponent", ""),
        mode=request.form.get("mode", "friend"),
        bot_level=request.form.get("bot_level", "1000"),
        variant=request.form.get("variant", "standard")
    )
    if err:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "game_id": gid})

@app.route("/api/chess/random", methods=["POST"])
def api_chess_random():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    return jsonify({"ok": True, **chess_engine.join_random_queue(user["username"], request.form.get("variant", "standard"))})

@app.route("/api/chess/legal", methods=["POST"])
def api_chess_legal():
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    targets = chess_engine.get_legal_targets(request.form.get("fen", ""), request.form.get("sq", ""), request.form.get("variant", "standard"))
    return jsonify({"ok": True, "targets": targets})

@app.route("/api/chess/move/<int:game_id>", methods=["POST"])
def api_chess_move(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False, "error": "Not logged in"}), 401
    res, err = chess_engine.make_player_move(game_id, user["username"], request.form.get("move", ""))
    if err:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, **res})

@app.route("/api/chess/bot-move/<int:game_id>", methods=["POST"])
def api_chess_bot_move(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    res = chess_engine.trigger_bot_move(game_id)
    return jsonify({"ok": bool(res), **(res or {})})

@app.route("/api/chess/review/<int:game_id>", methods=["POST"])
def api_chess_review(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    return jsonify({"ok": True, "steps": chess_engine.review_full_game(game_id)})

@app.route("/api/chess/delete/<int:game_id>", methods=["POST"])
def api_chess_delete(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    chess_engine.delete_chess_game(game_id, user["username"])
    return jsonify({"ok": True})

@app.route("/api/chess/status/<int:game_id>")
def api_chess_status(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    with chess_engine.get_db() as conn:
        g = conn.execute("SELECT * FROM chess_games WHERE id = ?", (game_id,)).fetchone()
        if not g:
            return jsonify({"ok": False}), 404
        v = g["variant"] or "standard"
        b = chess_engine.make_board(v, g["fen"])
        king_sq = b.king(b.turn)
        return jsonify({
            "ok": True,
            "fen": g["fen"],
            "status": g["status"],
            "moves_pgn": g["moves_pgn"],
            "pockets": chess_engine.get_crazyhouse_pockets(g["fen"], v),
            "check_sq": chess_engine.chess.square_name(king_sq) if (b.is_check() and king_sq is not None) else ""
        })

@app.route("/api/games/ttt/status/<int:game_id>")
def api_ttt_status(game_id):
    user, _ = get_current_user()
    if not user:
        return jsonify({"ok": False}), 401
    with games_dev.get_db() as conn:
        g = conn.execute("SELECT * FROM ttt_games WHERE id = ?", (game_id,)).fetchone()
        if not g:
            return jsonify({"ok": False}), 404
        return jsonify({
            "ok": True,
            "board": g["board"],
            "turn": g["turn"],
            "winner": g["winner"],
            "mode": g["mode"]
        })

if __name__ == "__main__":
    app.run(debug=True)
