"""출석 체크: 그룹방에서 '출석'을 입력하면 하루 한 번 명예 포인트가 쌓이고, 연속 출석일이 늘수록 보너스가 붙는다.
포인트는 방 안의 재미용 점수이며 다른 보상과 연결되어 있지 않다."""
import sqlite3

from telegram import Update
from telegram.ext import ContextTypes, MessageHandler, filters

import chatstats
import levels

BASE = 10          # 출석 1회 기본 점수
STEP = 2           # 연속 출석 하루가 늘 때마다 붙는 보너스(최대 6일 분까지)
WEEK_BONUS = 30    # 7일 연속을 채울 때마다 붙는 보너스

_decorate = None
_display_name = None


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS attend (chat_id INTEGER, user_id INTEGER, name TEXT, last_day TEXT, "
              "streak INTEGER, total INTEGER, days INTEGER, PRIMARY KEY (chat_id, user_id))")
    c.execute("CREATE TABLE IF NOT EXISTS attend_log (day TEXT, chat_id INTEGER, user_id INTEGER, seq INTEGER, "
              "PRIMARY KEY (day, chat_id, user_id))")
    return c


def _yesterday():
    from datetime import datetime, timedelta
    return (datetime.now(chatstats.KST) - timedelta(days=1)).strftime("%Y-%m-%d")


def gain_for(streak):
    return BASE + min(streak - 1, 6) * STEP + (WEEK_BONUS if streak % 7 == 0 else 0)


def check_in(chat_id, user_id, name):
    """출석 처리. 돌려주는 값: dict(new=이번에 처음 출석인지, streak, gained, total, seq)"""
    day = chatstats.today()
    with _conn() as c:
        row = c.execute("SELECT last_day, streak, total, days FROM attend WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()
        if row and row[0] == day:
            seq = c.execute("SELECT seq FROM attend_log WHERE day=? AND chat_id=? AND user_id=?", (day, chat_id, user_id)).fetchone()
            return {"new": False, "streak": row[1], "gained": 0, "total": row[2], "seq": seq[0] if seq else None}
        streak = (row[1] + 1) if row and row[0] == _yesterday() else 1
        gained = gain_for(streak)
        total = (row[2] if row else 0) + gained
        days = (row[3] if row else 0) + 1
        c.execute("INSERT INTO attend VALUES (?,?,?,?,?,?,?) ON CONFLICT(chat_id, user_id) DO UPDATE SET "
                  "name=excluded.name, last_day=excluded.last_day, streak=excluded.streak, total=excluded.total, days=excluded.days",
                  (chat_id, user_id, name, day, streak, total, days))
        seq = c.execute("SELECT COUNT(*) FROM attend_log WHERE day=? AND chat_id=?", (day, chat_id)).fetchone()[0] + 1
        c.execute("INSERT OR REPLACE INTO attend_log VALUES (?,?,?,?)", (day, chat_id, user_id, seq))
    return {"new": True, "streak": streak, "gained": gained, "total": total, "seq": seq}


def add_points(chat_id, user_id, name, points):
    """퀴즈 정답 등으로 받는 보너스 포인트를 누적에 더한다(출석 기록이 없으면 새로 만든다)."""
    with _conn() as c:
        c.execute("INSERT INTO attend VALUES (?,?,?,'',0,?,0) ON CONFLICT(chat_id, user_id) DO UPDATE SET "
                  "name=excluded.name, total=total+?", (chat_id, user_id, name, points, points))


def my_points(chat_id, user_id):
    with _conn() as c:
        row = c.execute("SELECT streak, total, days, last_day FROM attend WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()
        if not row:
            return None
        rank = c.execute("SELECT COUNT(*) FROM attend WHERE chat_id=? AND total > ?", (chat_id, row[1])).fetchone()[0] + 1
    streak = row[0] if row[3] in (chatstats.today(), _yesterday()) else 0  # 어제도 오늘도 안 했으면 연속이 끊긴 것
    return {"streak": streak, "total": row[1], "days": row[2], "rank": rank}


def top_points(chat_id, limit=5):
    with _conn() as c:
        return c.execute("SELECT name, total FROM attend WHERE chat_id=? ORDER BY total DESC, user_id LIMIT ?", (chat_id, limit)).fetchall()


def checkin_text(name, r):
    if r["new"]:
        bonus = ""
        if r["streak"] % 7 == 0:
            bonus = f"\n🦊 7일 연속 달성 보너스 +{WEEK_BONUS}P 🎉"
        return (f"🦊 {name}님 출석 완료! 🦊\n\n"
                f"🦊 오늘 {r['seq']}번째 출석\n"
                f"🦊 연속 {r['streak']}일째 · +{r['gained']}P{bonus}\n"
                f"🦊 누적 {r['total']}P")
    seq = f"오늘 {r['seq']}번째로 " if r["seq"] else ""
    return (f"🦊 {name}님은 {seq}이미 출석했어요!\n\n"
            f"🦊 연속 {r['streak']}일 · 누적 {r['total']}P\n"
            "내일 또 출석하면 보너스가 쌓여요 😊")


async def checkin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if not u or u.is_bot:
        return
    name = _display_name(u)
    r = check_in(update.effective_chat.id, u.id, name)
    name = f"{levels.badge(update.effective_chat.id, u.id)} {name}"
    text = checkin_text(name, r)
    await update.message.reply_text(text, entities=_decorate(text))


async def points(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if not u or u.is_bot:
        return
    name = _display_name(u)
    me = my_points(update.effective_chat.id, u.id)
    if not me:
        text = f"🦊 {name}님은 아직 출석 기록이 없어요.\n🦊 방에서 '출석'을 입력해 보세요!"
    else:
        lines = [f"🦊 {name}님의 출석 포인트 🦊", "",
                 f"🦊 누적 {me['total']}P · 출석 {me['days']}일",
                 f"🦊 현재 연속 {me['streak']}일 · 포인트 순위 {me['rank']}위", ""]
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        top = top_points(update.effective_chat.id)
        if top:
            lines.append("🦊 포인트 TOP 5")
            lines += [f"{medals.get(i, str(i) + '.')} {n} · {t}P" for i, (n, t) in enumerate(top, 1)]
        text = "\n".join(lines)
    await update.message.reply_text(text, entities=_decorate(text))


def register(app, decorate, display_name):
    global _decorate, _display_name
    _decorate, _display_name = decorate, display_name
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(출석|출석체크|출첵)\s*$"), checkin))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(포인트|내포인트|내 포인트)\s*$"), points))
