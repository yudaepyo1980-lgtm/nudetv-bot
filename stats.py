"""이용 통계: 하루 이용자 수와 버튼별 누른 횟수를 기록하고, 관리자가 /stats 로 본다.
이용자는 개인정보를 남기지 않으려고 숫자 ID 대신 되돌릴 수 없는 짧은 해시로만 기록한다."""
import hashlib
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

from telegram import Update
from telegram.ext import ApplicationHandlerStop, CommandHandler, ContextTypes, TypeHandler

import admin
import settings

log = logging.getLogger("stats")
KST = timezone(timedelta(hours=9))
KEEP_DAYS = 90
SALT = "nudetv-stats"

# 눌린 버튼(callback_data) → 보기 좋은 이름. 링크 버튼(바로가기·공식채널 등)은 텔레그램이 봇에 알려 주지 않아 셀 수 없음
LABELS = [
    ("picks", "분석 및 추천픽"), ("pk_today", "오늘의 추천픽"), ("pk_", "추천픽 종목"),
    ("analysis", "경기결과 스코어"), ("sc_", "스코어 종목"),
    ("events", "이벤트 목록"), ("ev_", "이벤트 상세"),
    ("fav", "관심 팀"), ("support", "1:1 문의"), ("menu", "메뉴로 돌아가기"), ("pr_post", "추천픽 결과 올리기"),
]


def _db():
    c = sqlite3.connect(settings.DB)
    c.execute("CREATE TABLE IF NOT EXISTS stat_users (day TEXT, uid TEXT, kind TEXT, PRIMARY KEY (day, uid, kind))")
    c.execute("CREATE TABLE IF NOT EXISTS stat_first (uid TEXT PRIMARY KEY, day TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS stat_clicks (day TEXT, label TEXT, n INTEGER, PRIMARY KEY (day, label))")
    return c


def today(offset=0):
    return (datetime.now(KST) - timedelta(days=offset)).strftime("%Y-%m-%d")


def _hash(uid):
    return hashlib.sha256(f"{SALT}:{uid}".encode()).hexdigest()[:12]


def label_for(data):
    if data.startswith("adm_") or data.startswith("favdel") or data.startswith("favadd"):
        return "관심 팀" if data.startswith("fav") else None  # 관리자 패널은 세지 않음
    for prefix, name in LABELS:
        if data == prefix or data.startswith(prefix):
            return name
    return "기타 버튼"


def record(update):
    """업데이트 하나를 기록한다 (이용자 수·버튼 클릭). 실패해도 봇 동작에는 영향이 없다."""
    user = update.effective_user
    chat = update.effective_chat
    if not user or user.is_bot:
        return
    kind = "1:1" if chat and chat.type == "private" else "그룹"
    day, uid = today(), _hash(user.id)
    with _db() as c:
        c.execute("INSERT OR IGNORE INTO stat_users VALUES (?, ?, ?)", (day, uid, kind))
        c.execute("INSERT OR IGNORE INTO stat_first VALUES (?, ?)", (uid, day))
        q = update.callback_query
        if q and q.data:
            name = label_for(q.data)
            if name:
                c.execute("INSERT INTO stat_clicks VALUES (?, ?, 1) ON CONFLICT(day, label) DO UPDATE SET n = n + 1", (day, name))
        cutoff = today(KEEP_DAYS)
        c.execute("DELETE FROM stat_users WHERE day < ?", (cutoff,))
        c.execute("DELETE FROM stat_clicks WHERE day < ?", (cutoff,))


async def collect(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    try:
        record(update)
    except Exception:
        log.exception("통계 기록 실패")


def _users(day, kind=None):
    with _db() as c:
        if kind:
            return c.execute("SELECT COUNT(DISTINCT uid) FROM stat_users WHERE day=? AND kind=?", (day, kind)).fetchone()[0]
        return c.execute("SELECT COUNT(DISTINCT uid) FROM stat_users WHERE day=?", (day,)).fetchone()[0]


def _new_users(day):
    with _db() as c:
        return c.execute("SELECT COUNT(*) FROM stat_first WHERE day=?", (day,)).fetchone()[0]


def _clicks(days):
    since = today(days - 1)
    with _db() as c:
        return c.execute("SELECT label, SUM(n) FROM stat_clicks WHERE day>=? GROUP BY label ORDER BY SUM(n) DESC", (since,)).fetchall()


def build_text():
    """관리자용 통계 글"""
    lines = ["📊 이용 통계", ""]
    t, y = today(), today(1)
    lines.append(f"오늘 이용자 {_users(t)}명 (1:1 {_users(t, '1:1')} · 그룹 {_users(t, '그룹')})")
    lines.append(f"어제 이용자 {_users(y)}명 · 오늘 처음 온 사람 {_new_users(t)}명")
    with _db() as c:
        total = c.execute("SELECT COUNT(*) FROM stat_first").fetchone()[0]
        month = c.execute("SELECT COUNT(DISTINCT uid) FROM stat_users WHERE day>=?", (today(29),)).fetchone()[0]
    lines.append(f"최근 30일 이용자 {month}명 · 기록 시작 뒤 누적 {total}명")
    lines += ["", "최근 7일 이용자"]
    vals = [(today(i), _users(today(i))) for i in range(6, -1, -1)]
    top = max([v for _, v in vals] + [1])
    for d, v in vals:
        lines.append(f"{d[5:]}  {'▇' * max(1 if v else 0, round(v * 12 / top))} {v}")
    for title, days in (("오늘 버튼", 1), ("최근 7일 버튼", 7)):
        rows = _clicks(days)
        lines += ["", f"{title} 누른 횟수"]
        lines += [f"{n}회  {label}" for label, n in rows[:8]] or ["아직 기록이 없어요."]
    lines += ["", "※ 이용자는 같은 사람을 하루에 한 번만 셉니다. 링크 버튼(바로가기·공식채널·이벤트 페이지)은 텔레그램이 알려 주지 않아 셀 수 없어요."]
    return "\n".join(lines)


async def stats_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat, user = update.effective_chat, update.effective_user
    if not await admin.can_admin(ctx.bot, user, chat):
        return
    try:
        await ctx.bot.send_message(user.id, build_text())
    except Exception:
        await update.message.reply_text("봇과의 1:1 대화에서 /start 를 한 번 보낸 뒤 다시 해 주세요. 통계는 방이 아니라 1:1 대화로만 보내 드려요.")
        return
    if chat.type != "private":
        await update.message.reply_text("1:1 대화로 보내 드렸어요 ✅")


def register(app):
    app.add_handler(TypeHandler(Update, collect), group=-9)  # 모든 입력을 세되, 다른 처리기를 막지 않음
    app.add_handler(CommandHandler("stats", stats_cmd))
