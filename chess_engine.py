import random
import chess
import chess.variant
from auth import get_db

VARIANTS = {
    "standard":   {"label": "Standard Chess",   "cls": chess.Board},
    "antichess":  {"label": "Antichess",        "cls": chess.variant.AntichessBoard},
    "atomic":     {"label": "Atomic Chess",     "cls": chess.variant.AtomicBoard},
    "koth":       {"label": "King of the Hill", "cls": chess.variant.KingOfTheHillBoard},
    "racing":     {"label": "Racing Kings",     "cls": chess.variant.RacingKingsBoard},
    "threecheck": {"label": "Three-Check",      "cls": chess.variant.ThreeCheckBoard},
    "crazyhouse": {"label": "Crazyhouse",       "cls": chess.variant.CrazyhouseBoard},
    "horde":      {"label": "Horde",            "cls": chess.variant.HordeBoard},
}

PIECE_VALUES = {
    chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
    chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 20000
}

def make_board(variant="standard", fen=None):
    cls = VARIANTS.get(variant, VARIANTS["standard"])["cls"]
    return cls(fen) if fen else cls()

def get_crazyhouse_pockets(fen, variant="standard"):
    if variant != "crazyhouse":
        return {"white": {}, "black": {}}
    board = make_board(variant, fen)
    pockets = {"white": {}, "black": {}}
    for color, key in [(chess.WHITE, "white"), (chess.BLACK, "black")]:
        pocket = board.pockets[color]
        for pt, sym in [(chess.PAWN, "P"), (chess.KNIGHT, "N"), (chess.BISHOP, "B"), (chess.ROOK, "R"), (chess.QUEEN, "Q")]:
            cnt = pocket.count(pt)
            if cnt > 0:
                pockets[key][sym] = cnt
    return pockets

def init_chess_db():
    with get_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chess_games (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                white_user TEXT NOT NULL,
                black_user TEXT NOT NULL,
                fen TEXT NOT NULL,
                moves_pgn TEXT DEFAULT '',
                moves_uci TEXT DEFAULT '',
                status TEXT DEFAULT 'active',
                mode TEXT DEFAULT 'friend',
                bot_level TEXT DEFAULT '600',
                variant TEXT DEFAULT 'standard',
                elo_settled INTEGER DEFAULT 0
            )
        """)
        conn.execute("CREATE TABLE IF NOT EXISTS chess_queue (username TEXT PRIMARY KEY, variant TEXT DEFAULT 'standard')")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chess_variant_ratings (
                username TEXT NOT NULL,
                variant TEXT NOT NULL,
                elo INTEGER DEFAULT 100,
                wins INTEGER DEFAULT 0,
                losses INTEGER DEFAULT 0,
                draws INTEGER DEFAULT 0,
                PRIMARY KEY (username, variant)
            )
        """)

def get_player_ratings_all(username):
    out = {}
    with get_db() as conn:
        for v in VARIANTS:
            conn.execute("INSERT OR IGNORE INTO chess_variant_ratings (username, variant, elo) VALUES (?, ?, 100)", (username, v))
            row = conn.execute("SELECT * FROM chess_variant_ratings WHERE username = ? AND variant = ?", (username, v)).fetchone()
            out[v] = dict(row)
    return out

def get_chess_leaderboard(variant="standard"):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM chess_variant_ratings WHERE variant = ? ORDER BY elo DESC LIMIT 10",
            (variant,)
        ).fetchall()
    return [dict(r) for r in rows]

def _update_elo(white_user, black_user, result_code, bot_level="600", variant="standard"):
    ratings_w = get_player_ratings_all(white_user)
    w_elo = ratings_w[variant]["elo"]
    is_bot = black_user.startswith("Bot_")
    if is_bot:
        b_elo = int(bot_level) if str(bot_level).isdigit() else 600
    else:
        b_elo = get_player_ratings_all(black_user)[variant]["elo"]

    expected_w = 1.0 / (1.0 + 10 ** ((b_elo - w_elo) / 400.0))
    delta = round(32 * (result_code - expected_w))

    with get_db() as conn:
        w_win = 1 if result_code == 1.0 else 0
        w_loss = 1 if result_code == 0.0 else 0
        w_draw = 1 if result_code == 0.5 else 0
        conn.execute(
            "UPDATE chess_variant_ratings SET elo = MAX(100, elo + ?), wins = wins + ?, losses = losses + ?, draws = draws + ? WHERE username = ? AND variant = ?",
            (delta, w_win, w_loss, w_draw, white_user, variant)
        )
        if not is_bot:
            conn.execute(
                "UPDATE chess_variant_ratings SET elo = MAX(100, elo - ?), wins = wins + ?, losses = losses + ?, draws = draws + ? WHERE username = ? AND variant = ?",
                (delta, w_loss, w_win, w_draw, black_user, variant)
            )
    return delta

def create_chess_game(white_user, black_user, mode="friend", bot_level="600", variant="standard", color="white"):
    if variant not in VARIANTS:
        variant = "standard"
    get_player_ratings_all(white_user)
    board = make_board(variant)

    # Handle color preference
    actual_white, actual_black = white_user, black_user.strip()
    if color == "black" or (color == "random" and random.choice([True, False])):
        actual_white, actual_black = actual_black, actual_white

    with get_db() as conn:
        if mode == "bot":
            lvl = max(100, min(2200, int(bot_level or 600)))
            bot_level = str(lvl)
            actual_black = f"Bot_{lvl}_ELO"
        else:
            target = conn.execute("SELECT username, is_dummy FROM users WHERE username = ?", (black_user.strip(),)).fetchone()
            if not target:
                return None, "Opponent username not found."
            if target["username"] == white_user:
                return None, "Cannot play against yourself."
            if target["is_dummy"]:
                mode, bot_level = "bot", "600"
                actual_black = f"Bot_600_ELO"
            else:
                get_player_ratings_all(target["username"])

        cur = conn.execute(
            "INSERT INTO chess_games (white_user, black_user, fen, mode, bot_level, variant) VALUES (?, ?, ?, ?, ?, ?)",
            (actual_white, actual_black, board.fen(), mode, bot_level, variant)
        )
        return cur.lastrowid, None

def join_random_queue(username, variant="standard"):
    if variant not in VARIANTS:
        variant = "standard"
    get_player_ratings_all(username)
    with get_db() as conn:
        other = conn.execute("SELECT username FROM chess_queue WHERE username != ? AND variant = ? LIMIT 1", (username, variant)).fetchone()
        if other:
            opp = other["username"]
            conn.execute("DELETE FROM chess_queue WHERE username IN (?, ?)", (username, opp))
            gid, _ = create_chess_game(opp, username, mode="random", variant=variant)
            return {"matched": True, "game_id": gid, "opponent": opp}
        conn.execute("INSERT OR REPLACE INTO chess_queue (username, variant) VALUES (?, ?)", (username, variant))
        return {"matched": False}

def get_legal_targets(fen, from_sq, variant="standard"):
    board = make_board(variant, fen)
    targets = []
    if from_sq.startswith("drop:"):
        piece_sym = from_sq.split(":")[1].upper()
        piece_type = chess.PIECE_SYMBOLS.index(piece_sym.lower())
        for m in board.legal_moves:
            if m.drop == piece_type:
                targets.append({"to": chess.square_name(m.to_square), "capture": False})
        return targets

    sq_idx = chess.parse_square(from_sq)
    for m in board.legal_moves:
        if m.from_square == sq_idx and m.drop is None:
            targets.append({"to": chess.square_name(m.to_square), "capture": board.is_capture(m)})
    return targets

def get_user_chess_games(username):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM chess_games WHERE white_user = ? OR black_user = ? ORDER BY id DESC LIMIT 12",
            (username, username)
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        v = d["variant"] or "standard"
        b = make_board(v, d["fen"])
        d["variant_label"] = VARIANTS.get(v, VARIANTS["standard"])["label"]
        d["in_check"] = b.is_check()
        king_sq = b.king(b.turn)
        d["check_sq"] = chess.square_name(king_sq) if (b.is_check() and king_sq is not None) else ""
        out.append(d)
    return out

def evaluate_board(board, variant="standard"):
    if board.is_variant_win():
        return 99999 if board.turn == chess.WHITE else -99999
    if board.is_variant_loss() or board.is_checkmate():
        return -99999 if board.turn == chess.WHITE else 99999
    if board.is_stalemate() or board.is_insufficient_material() or board.is_variant_draw():
        return 0
    score = 0
    for pt, val in PIECE_VALUES.items():
        score += len(board.pieces(pt, chess.WHITE)) * val
        score -= len(board.pieces(pt, chess.BLACK)) * val
    return -score if variant == "antichess" else score

def _minimax(board, depth, alpha, beta, maximizing, variant="standard"):
    if depth == 0 or board.is_game_over():
        return evaluate_board(board, variant), None
    legal = list(board.legal_moves)
    random.shuffle(legal)
    best = legal[0]

    if maximizing:
        max_ev = -100000
        for m in legal:
            board.push(m)
            ev, _ = _minimax(board, depth - 1, alpha, beta, False, variant)
            board.pop()
            if ev > max_ev:
                max_ev, best = ev, m
            alpha = max(alpha, ev)
            if beta <= alpha:
                break
        return max_ev, best
    else:
        min_ev = 100000
        for m in legal:
            board.push(m)
            ev, _ = _minimax(board, depth - 1, alpha, beta, True, variant)
            board.pop()
            if ev < min_ev:
                min_ev, best = ev, m
            beta = min(beta, ev)
            if beta <= alpha:
                break
        return min_ev, best

def _status_and_settle(conn, g, board):
    v = g["variant"] or "standard"
    if board.is_game_over():
        res = board.result()
        if res == "1-0":
            winner, code = g["white_user"], 1.0
        elif res == "0-1":
            winner, code = g["black_user"], 0.0
        else:
            if not g["elo_settled"]:
                _update_elo(g["white_user"], g["black_user"], 0.5, g["bot_level"], v)
            return "Draw", 1
        delta = _update_elo(g["white_user"], g["black_user"], code, g["bot_level"], v) if not g["elo_settled"] else 0
        return f"{winner} wins ({'+' if delta >= 0 else ''}{delta} ELO)", 1
    return "active", 0

def make_player_move(game_id, username, uci_move):
    with get_db() as conn:
        g = conn.execute("SELECT * FROM chess_games WHERE id = ?", (game_id,)).fetchone()
        if not g or g["status"] != "active":
            return None, "Game is over."
        v = g["variant"] or "standard"
        board = make_board(v, g["fen"])
        expected = g["white_user"] if board.turn == chess.WHITE else g["black_user"]
        if username != expected:
            return None, "Not your turn."

        try:
            move = chess.Move.from_uci(uci_move)
            if move not in board.legal_moves and len(uci_move) == 4:
                move = chess.Move.from_uci(uci_move + "q")
            if move not in board.legal_moves:
                return None, "Illegal move."
        except Exception:
            return None, "Invalid move."

        san_list = g["moves_pgn"].split() if g["moves_pgn"] else []
        uci_list = g["moves_uci"].split() if g["moves_uci"] else []
        san_list.append(board.san(move))
        uci_list.append(move.uci())
        board.push(move)

        status, settled = _status_and_settle(conn, g, board)
        king_sq = board.king(board.turn)
        conn.execute(
            "UPDATE chess_games SET fen = ?, moves_pgn = ?, moves_uci = ?, status = ?, elo_settled = ? WHERE id = ?",
            (board.fen(), " ".join(san_list), " ".join(uci_list), status, settled, game_id)
        )
        return {
            "fen": board.fen(),
            "moves_pgn": " ".join(san_list),
            "status": status,
            "last_uci": move.uci(),
            "check_sq": chess.square_name(king_sq) if (board.is_check() and king_sq is not None) else "",
            "pockets": get_crazyhouse_pockets(board.fen(), v),
            "needs_bot": (status == "active" and g["mode"] == "bot")
        }, None

def trigger_bot_move(game_id):
    with get_db() as conn:
        g = conn.execute("SELECT * FROM chess_games WHERE id = ?", (game_id,)).fetchone()
        if not g or g["status"] != "active" or g["mode"] != "bot":
            return None
        v = g["variant"] or "standard"
        board = make_board(v, g["fen"])
        lvl = int(g["bot_level"]) if str(g["bot_level"]).isdigit() else 600
        depth = 1 if lvl < 1100 else (2 if lvl < 1700 else 3)
        blunder_chance = max(0.0, min(0.75, (1800 - lvl) / 2200.0))

        if random.random() < blunder_chance:
            ai_move = random.choice(list(board.legal_moves))
        else:
            _, ai_move = _minimax(board, depth, -100000, 100000, board.turn == chess.WHITE, v)

        if not ai_move:
            return None
        san_list = g["moves_pgn"].split() if g["moves_pgn"] else []
        uci_list = g["moves_uci"].split() if g["moves_uci"] else []
        san_list.append(board.san(ai_move))
        uci_list.append(ai_move.uci())
        board.push(ai_move)

        status, settled = _status_and_settle(conn, g, board)
        king_sq = board.king(board.turn)
        conn.execute(
            "UPDATE chess_games SET fen = ?, moves_pgn = ?, moves_uci = ?, status = ?, elo_settled = ? WHERE id = ?",
            (board.fen(), " ".join(san_list), " ".join(uci_list), status, settled, game_id)
        )
        return {
            "fen": board.fen(),
            "moves_pgn": " ".join(san_list),
            "status": status,
            "last_uci": ai_move.uci(),
            "pockets": get_crazyhouse_pockets(board.fen(), v),
            "check_sq": chess.square_name(king_sq) if (board.is_check() and king_sq is not None) else ""
        }

def review_full_game(game_id):
    with get_db() as conn:
        g = conn.execute("SELECT * FROM chess_games WHERE id = ?", (game_id,)).fetchone()
    if not g:
        return []
    v = g["variant"] or "standard"
    uci_moves = g["moves_uci"].split() if g["moves_uci"] else []
    board = make_board(v)
    steps = [{"step": 0, "fen": board.fen(), "san": "Start", "uci": "", "tag": "Starting Position", "eval": "0.0"}]

    for idx, uci in enumerate(uci_moves):
        is_white = (idx % 2 == 0)
        before_score, best_m = _minimax(board, 1, -100000, 100000, is_white, v)
        move = chess.Move.from_uci(uci)
        san = board.san(move)
        best_san = board.san(best_m) if best_m and best_m != move else ""
        board.push(move)
        after_score, _ = _minimax(board, 1, -100000, 100000, not is_white, v)

        loss = (before_score - after_score) if is_white else (after_score - before_score)
        if best_m and move == best_m:
            tag = "⭐ Best Move"
        elif loss >= 250:
            tag = f"💥 Blunder (Best was {best_san})" if best_san else "💥 Blunder"
        elif loss >= 120:
            tag = f"❌ Mistake (Best was {best_san})" if best_san else "❌ Mistake"
        elif loss >= 50:
            tag = "⚠️ Inaccuracy"
        else:
            tag = "✅ Good Move"

        pawns = round(after_score / 100.0, 2)
        steps.append({
            "step": idx + 1, "fen": board.fen(),
            "san": f"{(idx // 2) + 1}{'.' if is_white else '...'} {san}",
            "uci": uci, "tag": tag, "eval": f"{'+' if pawns > 0 else ''}{pawns}"
        })
    return steps

def delete_chess_game(game_id, username):
    with get_db() as conn:
        conn.execute("DELETE FROM chess_games WHERE id = ? AND (white_user = ? OR black_user = ?)", (game_id, username, username))
