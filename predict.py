"""승부 예측 이벤트: 오늘 경기 하나를 골라 '어느 팀이 이길까?' 투표를 올리고, 경기가 끝나면 결과와 맞힌 사람을 발표한다.
맞힌 사람은 방 안의 명예 포인트를 받는다(현금성 보상 아님). 관리자는 방에서 /predict on|off|now|<팀 이름>|status|hour N."""
import asyncio
import logging
import time
from datetime import datetime, timedelta

import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

import attend
import chatstats
import settings
import sports

log = logging.getLogger("predict")
POINTS = 30
POST_HOUR = 10
# 자동으로 고를 때 먼저 보는 리그 순서
PRIORITY = ["kbo", "epl", "kleague", "mlb", "nba", "primera", "bundesliga", "seria", "ligue1", "kbl", "kovo", "wkovo",
            "acl", "wkbl", "jleague", "npb", "mls", "wkleague", "kleague2", "eredivisie"]
KST = chatstats.KST

_decorate = None
_display_name = None
_cache = {}
_last_edit = {}


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS pred_game (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, game_id TEXT, msg_id INTEGER, "
              "sport TEXT, league TEXT, home TEXT, away TEXT, start_at TEXT, day TEXT, result TEXT, revealed INTEGER DEFAULT 0)")
    c.execute("CREATE TABLE IF NOT EXISTS pred_pick (pred_id INTEGER, user_id INTEGER, name TEXT, pick TEXT, ts REAL, "
              "PRIMARY KEY (pred_id, user_id))")
    return c


def cfg():
    chat = settings.get("predict.chat")
    return {"on": settings.get("predict.on") == "1", "chat": int(chat) if chat else None,
            "hour": int(settings.get("predict.post_hour", str(POST_HOUR)))}


def _now():
    return datetime.now(KST).replace(tzinfo=None)


def _start(g):
    return datetime.fromisoformat(g["gameDateTime"])


async def fetch_games(frm, to):
    """네이버 일정에서 frm~to(YYYY-MM-DD) 경기들 (2분 캐시)"""
    key = (frm, to)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    cats = sorted({c for _, cs in sports.SPORTS.values() for c in cs})
    async with httpx.AsyncClient(timeout=20, headers=sports.HEADERS) as c:
        res = await asyncio.gather(*[c.get(sports.API, params={"fields": "basic,schedule", "upperCategoryId": cat,
                                                               "fromDate": frm, "toDate": to, "size": 500}) for cat in cats],
                                   return_exceptions=True)
    games, ok = [], 0
    for r in res:
        if isinstance(r, Exception):
            continue
        ok += 1
        games += r.json().get("result", {}).get("games", [])
    if not ok:
        raise RuntimeError("네이버 일정 조회 실패")
    games = [g for g in games if g.get("homeTeamName") and g.get("awayTeamName")]
    _cache[key] = (time.time(), games)
    return games


def _already(chat_id):
    with _conn() as c:
        return {r[0] for r in c.execute("SELECT game_id FROM pred_game WHERE chat_id=?", (chat_id,))}


async def pick_game(chat_id, keyword=None):
    """예측에 쓸 경기를 고른다. 키워드가 있으면 그 팀 경기, 없으면 우선순위가 높은 리그의 가장 이른 경기."""
    now = _now()
    games = await fetch_games(now.strftime("%Y-%m-%d"), (now + timedelta(days=1)).strftime("%Y-%m-%d"))
    used = _already(chat_id)
    cand = [g for g in games if g.get("statusCode") == "BEFORE" and not g.get("cancel") and g["gameId"] not in used
            and not g.get("timeTbd") and now + timedelta(minutes=30) <= _start(g) <= now + timedelta(hours=18)]
    if keyword:
        k = keyword.lower()
        cand = [g for g in cand if k in f"{g['homeTeamName']} {g['awayTeamName']}".lower()]
    if not cand:
        return None
    rank = lambda g: PRIORITY.index(g["categoryId"]) if g["categoryId"] in PRIORITY else len(PRIORITY)
    cand.sort(key=lambda g: (rank(g), _start(g)))
    return cand[0]


def _options(sport):
    return ["H", "D", "A"] if sport == "football" else ["H", "A"]


def _counts(pred_id):
    with _conn() as c:
        rows = c.execute("SELECT pick, COUNT(*) FROM pred_pick WHERE pred_id=? GROUP BY pick", (pred_id,)).fetchall()
    return {p: n for p, n in rows}


def markup(pred_id, sport, home, away):
    cnt = _counts(pred_id)
    names = {"H": f"🏠 {home}", "D": "🤝 무승부", "A": f"✈️ {away}"}
    rows = [[InlineKeyboardButton(f"{names[o]}  {cnt.get(o, 0)}명" if cnt.get(o) else names[o], callback_data=f"pred_{pred_id}_{o}")]
            for o in _options(sport)]
    return InlineKeyboardMarkup(rows)


def post_text(g):
    st = _start(g)
    return (f"🦊 승부 예측 🦊\n\n🦊 {g['categoryName']}\n🦊 {g['homeTeamName']} vs {g['awayTeamName']}\n"
            f"🦊 경기 시작 {st.strftime('%m.%d %H:%M')}\n\n어느 쪽이 이길까요? 아래 버튼으로 예측해 보세요!\n"
            f"🦊 경기 시작 전까지는 다시 눌러 바꿀 수 있어요. 맞히면 +{POINTS}P!")


async def post_prediction(bot, chat_id, keyword=None):
    g = await pick_game(chat_id, keyword)
    if not g:
        return None
    with _conn() as c:
        cur = c.execute("INSERT INTO pred_game (chat_id, game_id, sport, league, home, away, start_at, day) VALUES (?,?,?,?,?,?,?,?)",
                        (chat_id, g["gameId"], g["superCategoryId"], g["categoryName"], g["homeTeamName"], g["awayTeamName"],
                         g["gameDateTime"], chatstats.today()))
        pid = cur.lastrowid
    text = post_text(g)
    try:
        msg = await bot.send_message(chat_id, text, entities=_decorate(text), reply_markup=markup(pid, g["superCategoryId"], g["homeTeamName"], g["awayTeamName"]))
    except Exception:
        with _conn() as c:  # 올리지 못했으면 기록을 지워 다시 시도할 수 있게 한다
            c.execute("DELETE FROM pred_game WHERE id=?", (pid,))
        raise
    with _conn() as c:
        c.execute("UPDATE pred_game SET msg_id=? WHERE id=?", (msg.message_id, pid))
    return msg


async def vote(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    _, pid, opt = q.data.split("_")
    pid = int(pid)
    with _conn() as c:
        row = c.execute("SELECT sport, home, away, start_at, revealed, msg_id, chat_id FROM pred_game WHERE id=?", (pid,)).fetchone()
        if not row or row[4]:
            await q.answer("마감된 예측이에요.", show_alert=True)
            return
        sport, home, away, start_at, _, msg_id, chat_id = row
        if _now() >= datetime.fromisoformat(start_at):
            await q.answer("경기가 이미 시작되어 마감됐어요.", show_alert=True)
            return
        old = c.execute("SELECT pick FROM pred_pick WHERE pred_id=? AND user_id=?", (pid, q.from_user.id)).fetchone()
        c.execute("INSERT OR REPLACE INTO pred_pick VALUES (?,?,?,?,?)", (pid, q.from_user.id, _display_name(q.from_user), opt, time.time()))
    label = {"H": home, "A": away, "D": "무승부"}[opt]
    await q.answer(f"{label} 선택! " + ("(바꿨어요)" if old and old[0] != opt else "결과를 기다려 주세요 🎉"))
    if old and old[0] == opt:
        return
    if time.time() - _last_edit.get(pid, 0) >= 4:  # 참여 인원 표시는 너무 자주 고치지 않는다
        _last_edit[pid] = time.time()
        try:
            await q.edit_message_reply_markup(reply_markup=markup(pid, sport, home, away))
        except Exception:
            pass


def _winner_label(res, home, away):
    return {"HOME": f"{home} 승", "AWAY": f"{away} 승", "DRAW": "무승부"}.get(res, "")


async def _finish(bot, pid, chat_id, msg_id, text, markup_none=True):
    if markup_none and msg_id:
        try:
            await bot.edit_message_reply_markup(chat_id, msg_id, reply_markup=None)
        except Exception:
            pass
    await bot.send_message(chat_id, text, entities=_decorate(text))


async def check_results(bot):
    """시작한 지 지난 예측들의 경기 결과를 확인해서 발표한다."""
    now = _now()
    with _conn() as c:
        rows = list(c.execute("SELECT id, chat_id, game_id, msg_id, sport, league, home, away, start_at FROM pred_game WHERE revealed=0"))
    for pid, chat_id, game_id, msg_id, sport, league, home, away, start_at in rows:
        start = datetime.fromisoformat(start_at)
        if now < start + timedelta(minutes=60):
            continue
        games = await fetch_games(start.strftime("%Y-%m-%d"), (start + timedelta(days=1)).strftime("%Y-%m-%d"))
        g = next((x for x in games if x["gameId"] == game_id), None)
        void = None
        if g and (g.get("cancel") or g.get("suspended")):
            void = "경기가 취소되거나 연기되어 이번 예측은 무효예요."
        elif g and g.get("statusCode") == "RESULT":
            pass
        elif now > start + timedelta(hours=36):
            void = "경기 결과를 확인하지 못해 이번 예측은 무효예요."
        else:
            continue
        with _conn() as c:
            c.execute("UPDATE pred_game SET revealed=1, result=? WHERE id=?", ("VOID" if void else g["winner"], pid))
            picks = list(c.execute("SELECT user_id, name, pick FROM pred_pick WHERE pred_id=? ORDER BY ts", (pid,)))
        if void:
            await _finish(bot, pid, chat_id, msg_id, f"🦊 승부 예측 결과 🦊\n\n🦊 {home} vs {away}\n🦊 {void}")
            continue
        res = g["winner"]
        right = {"HOME": "H", "AWAY": "A", "DRAW": "D"}.get(res)
        winners = [(u, n) for u, n, p in picks if p == right]
        for u, n in winners:
            attend.add_points(chat_id, u, n, POINTS)
        lines = ["🦊 승부 예측 결과 🦊", "", f"🦊 {league}", f"🦊 {home} {g['homeTeamScore']} : {g['awayTeamScore']} {away}",
                 f"🦊 결과: {_winner_label(res, home, away)}", ""]
        if picks:
            lines.append(f"🦊 참여 {len(picks)}명 · 적중 {len(winners)}명" + (f" (+{POINTS}P)" if winners else ""))
        else:
            lines.append("🦊 이번엔 참여한 분이 없었어요.")
        if winners:
            lines += ["", "🦊 적중자"] + [f"🎯 {n}" for _, n in winners[:15]]
            if len(winners) > 15:
                lines.append(f"… 외 {len(winners) - 15}명")
        await _finish(bot, pid, chat_id, msg_id, "\n".join(lines))


async def loop(bot):
    await asyncio.sleep(55)
    last_check = 0
    while True:
        try:
            c = cfg()
            if time.time() - last_check >= 180:
                last_check = time.time()
                await check_results(bot)
            if c["on"] and c["chat"]:
                now = datetime.now(KST)
                with _conn() as db:
                    done = db.execute("SELECT 1 FROM pred_game WHERE chat_id=? AND day=?", (c["chat"], chatstats.today())).fetchone()
                if not done and now.hour >= c["hour"]:
                    await post_prediction(bot, c["chat"])
        except Exception:
            log.exception("승부 예측 반복 처리 실패")
        await asyncio.sleep(60)


async def my_record(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u, chat_id = update.effective_user, update.effective_chat.id
    if not u or u.is_bot:
        return
    with _conn() as c:
        done = list(c.execute("SELECT g.result, p.pick FROM pred_pick p JOIN pred_game g ON g.id=p.pred_id "
                              "WHERE g.chat_id=? AND p.user_id=? AND g.revealed=1 AND g.result!='VOID'", (chat_id, u.id)))
        top = list(c.execute("SELECT p.name, SUM(CASE WHEN (g.result='HOME' AND p.pick='H') OR (g.result='AWAY' AND p.pick='A') "
                             "OR (g.result='DRAW' AND p.pick='D') THEN 1 ELSE 0 END) AS hit, COUNT(*) FROM pred_pick p "
                             "JOIN pred_game g ON g.id=p.pred_id WHERE g.chat_id=? AND g.revealed=1 AND g.result!='VOID' "
                             "GROUP BY p.user_id ORDER BY hit DESC, COUNT(*) LIMIT 5", (chat_id,)))
    mapping = {"HOME": "H", "AWAY": "A", "DRAW": "D"}
    hit = sum(1 for r, p in done if mapping.get(r) == p)
    name = _display_name(u)
    if not done:
        text = f"🦊 {name}님은 아직 끝난 예측 기록이 없어요.\n🦊 올라오는 승부 예측에 참여해 보세요!"
    else:
        lines = [f"🦊 {name}님의 예측 전적 🦊", "", f"🦊 적중 {hit}회 / 참여 {len(done)}회 ({hit * 100 // len(done)}%)"]
        if top:
            lines += ["", "🦊 적중왕 TOP 5"] + [f"{i}. {n} · {h}회 적중 ({t}회 참여)" for i, (n, h, t) in enumerate(top, 1)]
        text = "\n".join(lines)
    await update.message.reply_text(text, entities=_decorate(text))


async def predict_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """관리자 명령(그룹에서): on / off / now / 팀이름 / status / hour N"""
    u, chat = update.effective_user, update.effective_chat
    if not settings.is_admin(u.id) or chat.type == "private":
        return
    a = ctx.args or []
    sub = a[0].lower() if a else "status"
    c = cfg()
    if sub == "on":
        settings.set_("predict.chat", str(chat.id)); settings.set_("predict.on", "1")
        settings.log_change(u.id, u.full_name, "승부 예측을 켰어요")
        await update.message.reply_text(f"✅ 이 방에서 승부 예측을 켰어요. 매일 {c['hour']}시 이후에 오늘 경기 하나를 자동으로 올려요.")
    elif sub == "off":
        settings.set_("predict.on", "0")
        settings.log_change(u.id, u.full_name, "승부 예측을 껐어요")
        await update.message.reply_text("승부 예측을 껐어요. (이미 올라간 예측은 결과가 나오면 발표돼요)")
    elif sub == "hour" and len(a) == 2 and a[1].isdigit() and 0 <= int(a[1]) <= 23:
        settings.set_("predict.post_hour", a[1])
        await update.message.reply_text(f"자동으로 올리는 시각을 {a[1]}시로 바꿨어요.")
    elif sub == "status":
        room = "이 방" if c["chat"] == chat.id else (str(c["chat"]) if c["chat"] else "정해지지 않음")
        await update.message.reply_text(f"승부 예측: {'켜짐' if c['on'] else '꺼짐'} · 방: {room} · 올리는 시각 {c['hour']}시 이후\n"
                                        "명령: /predict on | off | now | 팀이름 | hour N")
    else:  # now 또는 팀 이름
        keyword = None if sub == "now" else " ".join(a)
        try:
            m = await post_prediction(ctx.bot, chat.id, keyword)
        except Exception:
            log.exception("승부 예측 올리기 실패")
            await update.message.reply_text("경기 일정을 불러오지 못했어요. 잠시 후 다시 해 주세요.")
            return
        if m is None:
            await update.message.reply_text("예측에 쓸 수 있는 경기를 찾지 못했어요. (시작 30분 전~18시간 안에 시작하고 아직 안 올린 경기만 가능해요)")


def register(app, decorate, display_name):
    global _decorate, _display_name
    _decorate, _display_name = decorate, display_name
    app.add_handler(CallbackQueryHandler(vote, pattern=r"^pred_\d+_[HDA]$"))
    app.add_handler(CommandHandler("predict", predict_cmd))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(예측|내예측|예측전적)\s*$"), my_record))
