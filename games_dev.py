import random
from datetime import date
from auth import get_db

WORDLE_RAW = """
ABIDE ABOUT ABOVE ABUSE ACTOR ACUTE ADMIT ADOPT ADULT AFTER AGAIN AGENT AGREE AHEAD ALARM ALBUM ALERT ALIEN ALIGN ALIKE ALIVE ALLOW ALONE ALONG ALTER AMBER AMONG ANGEL ANGER ANGLE ANGRY APART APPLE APPLY ARENA ARGUE ARISE ARMOR AROMA ARRAY ARROW ASIDE ASSET AUDIO AUDIT AVOID AWAKE AWARD AWARE
ABACK ABIDE ABODE ABOUT ABOVE ABUSE ACIDS ACORN ACRES ACTED ACTOR ACUTE ADDED ADMIT ADOPT ADULT AFTER AGAIN AGENT AGREE AHEAD AIDED AISLE ALARM ALBUM ALERT ALIKE ALIVE ALLOW ALOFT ALONE ALONG ALTER AMONG ANGER ANGLE ANGRY ANKLE ANNEX ANNOY ANVIL APART APPLE APPLY AREAS ARENA ARGOS ARGUE ARIES
ARISE ARMED ARMOR AROAR AROSE ARRAY ASIDE ASSET ATTIC AUDIO AUDIT AURAS AVOID AWAIT AWAKE AWARD AWARE AWASH AWFUL BACKS BADGE BADLY BAGEL BAKED BAKER BAKES BANKS BARON BASES BASIC BASIN BASIS BATCH BATHE BATHS BEACH BEAST BEATS BEFIT BEGAN BEGET BEGIN BEGOT BEGUN BEIGE BEING BELOW BENCH BERTH
BESET BEVEL BIBLE BIKES BILLS BILLY BIRCH BIRDS BIRTH BISON BITES BLACK BLADE BLAME BLAND BLANK BLARE BLAST BLAZE BLEAK BLEAT BLEED BLEND BLESS BLIMP BLIND BLINK BLISS BLITZ BLOAT BLOCK BLOG BLOND BLOOD BLOOM BLOT BLOWN BLOWS BLUER BLUES BLUFF BLUNT BLURB BLURT BLUSH BOARD BOAR BOAST BOAT BOATS
BOBBY BODES BOGUS BONDS BONES BONEY BONGO BONUS BOOBY BOOKS BOOMS BOOST BOOTH BOOTS BOOZE BORAX BORED BORER BORES BORN BORNE BOSOM BOSS BOTCH BOTH BOUGH BOUND BOUT BOWED BOWEL BOWER BOWLS BOXED BOXER BOXES BRACE BRACK BRAD BRAG BRAID BRAIN BRAKE BRAND BRASH BRASS BRAVE BRAVO BRAWL BRAWN BRAYS
BRAZE BREAD BREAK BREED BREVE BREW BRIBE BRICK BRIDE BRIEF BRIG BRIM BRINE BRING BRINK BRINY BRISK BROAD BROIL BROKE BROOD BROOK BROOM BROTH BROWN BROWSE BRUIN BRUIT BRUNT BRUSH BRUTE BUCK BUCKET BUDS BUGGY BUGLE BUILD BUILT BULB BULGE BULK BULL BULLY BUMP BUMPY BUNCH BUNNY BUOY BURBS BURGS BURNS
BURNT BURPS BURRO BURST BURY BUSES BUSHY BUST BUSY BUTCH BUTTE BUTTS BUYER BUZZ BYLAW BYTES CABLE CALIF CARRY CATCH CAUSE CHAIN CHAIR CHART CHASE CHEAP CHECK CHEST CHIEF CHILD CHINA CHOSE CIVIL CLAIM CLASS CLEAN CLEAR CLICK CLOCK CLOSE COACH COAST COULD COUNT COURT COVER CRAFT CRASH CREAM CRIME CROSS
CROWD CROWN CURVE CYCLE DAILY DANCE DATED DEALT DEATH DEBUT DELAY DEPTH DOING DOUBT DOZEN DRAFT DRAMA DRAWN DREAM DRESS DRILL DRINK DRIVE DROVE DYING EAGER EARLY EARTH EIGHT ELITE EMPTY ENEMY ENJOY ENTER ENTRY EQUAL ERROR EVENT EVERY EXACT EXIST EXTRA FAITH FALSE FAULT FIBER FIELD FIFTH FIFTY
FIGHT FINAL FIRST FIXED FLASH FLEET FLOOR FLUID FOCUS FORCE FORTH FORTY FORUM FOUND FRAME FRANK FRAUD FRESH FRONT FRUIT FULLY FUNNY GIANT GIVEN GLASS GLOBE GOING GRACE GRADE GRAND GRANT GRASS GREAT GREEN GROSS GROUP GROWN GUARD GUESS GUEST GUIDE HAPPY HARRY HEART HEAVY HENCE HENRY HORSE HOTEL
HOUSE HUMAN IDEAL IMAGE INDEX INNER INPUT ISSUE JAPAN JIMMY JOINT JONES JUDGE KNOWN LABEL LARGE LASER LATER LAUGH LAYER LEARN LEASE LEAST LEAVE LEGAL LEVEL LEWIS LIGHT LIMIT LINKS LIVES LOCAL LOGIC LOOSE LOWER LUCKY LUNCH LYING MAGIC MAJOR MAKER MARCH MARIA MATCH MAYBE MAYOR MEANT MEDIA METAL
MIGHT MINOR MINUS MIXED MODEL MONEY MONTH MORAL MOTOR MOUNT MOUSE MOUTH MOVIE MUSIC NEEDS NEVER NEWLY NIGHT NOISE NORTH NOTED NOVEL NURSE OCCUR OCEAN OFFER OFTEN ORDER OTHER OUGHT PAINT PANEL PAPER PARTY PEACE PETER PHASE PHONE PHOTO PIECE PILOT PITCH PLACE PLAIN PLANE PLANT PLATE POINT POUND
POWER PRESS PRICE PRIDE PRIME PRINT PRIOR PRIZE PROOF PROUD PROVE QUEEN QUICK QUIET QUITE RADIO RAISE RANGE RAPID RATIO REACH READY REFER RIGHT RIVAL RIVER ROBIN ROGER ROMAN YIELD YOUNG YOUTH ZEBRA
"""
WORDLE_WORDS = sorted(list({w.strip() for w in WORDLE_RAW.split() if len(w.strip()) == 5}))

def init_games_db():
    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS reaction_scores (user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, best_ms INTEGER NOT NULL)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ttt_games (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player_x TEXT NOT NULL,
                player_o TEXT NOT NULL,
                board TEXT DEFAULT '.........',
                turn TEXT DEFAULT 'X',
                winner TEXT DEFAULT '',
                mode TEXT DEFAULT 'classic'
            )
        """)
        conn.execute("CREATE TABLE IF NOT EXISTS wordle_stats (user_id INTEGER PRIMARY KEY, streak INTEGER DEFAULT 0, last_won_date TEXT DEFAULT '')")
        conn.execute("CREATE TABLE IF NOT EXISTS snake_scores (user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, high_score INTEGER NOT NULL)")
        cols = [c["name"] for c in conn.execute("PRAGMA table_info(ttt_games)")]
        if "mode" not in cols:
            conn.execute("ALTER TABLE ttt_games ADD COLUMN mode TEXT DEFAULT 'classic'")
def _check_ttt_winner(board, player_x, player_o):
    wins = [(0,1,2),(3,4,5),(6,7,8),(0,3,6),(1,4,7),(2,5,8),(0,4,8),(2,4,6)]
    for a, b, c in wins:
        if board[a] != "." and board[a] == board[b] == board[c]:
            return player_x if board[a] == "X" else player_o
    if "." not in board:
        return "Draw"
    return ""

def create_ttt_game(username, opponent, mode="classic", side="random"):
    with get_db() as conn:
        opp = opponent.strip()
        if not opp:
            return False, "Opponent required."
        if opp == username:
            return False, "Cannot play against yourself."

        target = conn.execute("SELECT username FROM users WHERE username = ?", (opp,)).fetchone()
        if not target and not opp.startswith("Bot_"):
            return False, "Opponent username not found."

        # Assign X and O based on side preference
        p_x, p_o = username, opp
        if side == "o" or (side == "random" and random.choice([True, False])):
            p_x, p_o = opp, username

        conn.execute(
            "INSERT INTO ttt_games (player_x, player_o, board, turn, mode) VALUES (?, ?, '.........', 'X', ?)",
            (p_x, p_o, mode)
        )
        return True, None

def _apply_ttt_step(board, mark, mode, from_idx, to_idx):
    count = board.count(mark)
    if mode == "chinese" and count >= 3:
        if from_idx is None or from_idx < 0 or from_idx > 8 or board[from_idx] != mark:
            return False
        if to_idx < 0 or to_idx > 8 or board[to_idx] != ".":
            return False
        board[from_idx] = "."
        board[to_idx] = mark
        return True
    else:
        if to_idx < 0 or to_idx > 8 or board[to_idx] != ".":
            return False
        board[to_idx] = mark
        return True

def _bot_ttt_step(board, mark, mode):
    empty = [i for i, v in enumerate(board) if v == "."]
    if not empty:
        return
    if mode == "chinese" and board.count(mark) >= 3:
        mine = [i for i, v in enumerate(board) if v == mark]
        board[random.choice(mine)] = "."
        board[random.choice(empty)] = mark
    else:
        board[random.choice(empty)] = mark

def make_ttt_move_live(game_id, username, to_idx, from_idx=None):
    to_idx = int(to_idx)
    from_idx = int(from_idx) if (from_idx is not None and str(from_idx) != "") else None
    with get_db() as conn:
        g = conn.execute("SELECT * FROM ttt_games WHERE id = ?", (game_id,)).fetchone()
        if not g or g["winner"]:
            return None
        if (g["turn"] == "X" and username != g["player_x"]) or (g["turn"] == "O" and username != g["player_o"]):
            return None

        board = list(g["board"])
        mode = g["mode"] or "classic"
        if not _apply_ttt_step(board, g["turn"], mode, from_idx, to_idx):
            return None

        winner = _check_ttt_winner(board, g["player_x"], g["player_o"])
        next_turn = "O" if g["turn"] == "X" else "X"

        next_user = g["player_o"] if next_turn == "O" else g["player_x"]
        is_dummy = conn.execute("SELECT is_dummy FROM users WHERE username = ?", (next_user,)).fetchone()
        if not winner and is_dummy and is_dummy["is_dummy"]:
            _bot_ttt_step(board, next_turn, mode)
            winner = _check_ttt_winner(board, g["player_x"], g["player_o"])
            next_turn = "O" if next_turn == "X" else "X"

        b_str = "".join(board)
        conn.execute("UPDATE ttt_games SET board = ?, turn = ?, winner = ? WHERE id = ?", (b_str, next_turn, winner, game_id))
        return {"board": b_str, "turn": next_turn, "winner": winner, "mode": mode}

def forfeit_ttt_game(game_id, username):
    with get_db() as conn:
        g = conn.execute("SELECT * FROM ttt_games WHERE id = ?", (game_id,)).fetchone()
        if not g or g["winner"]:
            return None
        winner = g["player_o"] if username == g["player_x"] else g["player_x"]
        conn.execute("UPDATE ttt_games SET winner = ? WHERE id = ?", (f"{winner} (Forfeit)", game_id))
        return f"{winner} (Forfeit)"

def delete_ttt_game(game_id, username):
    with get_db() as conn:
        conn.execute("DELETE FROM ttt_games WHERE id = ? AND (player_x = ? OR player_o = ?)", (game_id, username, username))

def get_user_ttt_games(username):
    with get_db() as conn:
        rows = conn.execute("SELECT * FROM ttt_games WHERE player_x = ? OR player_o = ? ORDER BY id DESC LIMIT 10", (username, username)).fetchall()
    return [dict(r) for r in rows]

def record_reaction_score(user_id, username, ms):
    ms = int(ms)
    if 50 <= ms <= 10000:
        with get_db() as conn:
            row = conn.execute("SELECT best_ms FROM reaction_scores WHERE user_id = ?", (user_id,)).fetchone()
            if not row or ms < row["best_ms"]:
                conn.execute("INSERT INTO reaction_scores (user_id, username, best_ms) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET best_ms = excluded.best_ms", (user_id, username, ms))

def get_reaction_leaderboard():
    with get_db() as conn:
        rows = conn.execute("SELECT username, best_ms FROM reaction_scores ORDER BY best_ms ASC LIMIT 10").fetchall()
    return [dict(r) for r in rows]

def record_snake_score(user_id, username, score):
    score = int(score)
    with get_db() as conn:
        row = conn.execute("SELECT high_score FROM snake_scores WHERE user_id = ?", (user_id,)).fetchone()
        if not row or score > row["high_score"]:
            conn.execute("INSERT INTO snake_scores (user_id, username, high_score) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET high_score = excluded.high_score", (user_id, username, score))

def get_snake_leaderboard():
    with get_db() as conn:
        rows = conn.execute("SELECT username, high_score FROM snake_scores ORDER BY high_score DESC LIMIT 10").fetchall()
    return [dict(r) for r in rows]

def get_daily_word():
    return WORDLE_WORDS[date.today().toordinal() % len(WORDLE_WORDS)]

def get_wordle_status(user_id):
    today_str = date.today().isoformat()
    with get_db() as conn:
        row = conn.execute("SELECT streak, last_won_date FROM wordle_stats WHERE user_id = ?", (user_id,)).fetchone()
    return {"streak": row["streak"] if row else 0, "solved_today": bool(row and row["last_won_date"] == today_str)}

def record_wordle_win(user_id):
    today_str = date.today().isoformat()
    with get_db() as conn:
        row = conn.execute("SELECT streak, last_won_date FROM wordle_stats WHERE user_id = ?", (user_id,)).fetchone()
        if row and row["last_won_date"] == today_str:
            return row["streak"]
        new_streak = (row["streak"] + 1) if row else 1
        conn.execute("INSERT INTO wordle_stats (user_id, streak, last_won_date) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET streak = excluded.streak, last_won_date = excluded.last_won_date", (user_id, new_streak, today_str))
    return new_streak
