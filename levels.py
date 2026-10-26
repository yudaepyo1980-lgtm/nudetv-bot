"""레벨과 칭호: 그룹방에서 채팅한 누적 횟수로 칭호가 올라간다. 순위·출석 글에는 칭호 배지가 붙고, 승급하면 방에 알려 준다."""
from telegram import Update
from telegram.ext import ContextTypes, MessageHandler, filters

import chatstats

# (필요 누적 채팅수, 칭호, 아이콘)
LEVELS = [(0, "새내기", "🌱"), (100, "열혈팬", "🔥"), (500, "고수", "⚡"), (1500, "달인", "💎"), (5000, "전설", "🏆")]

_decorate = None
_display_name = None


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS lvl (chat_id INTEGER, user_id INTEGER, total INTEGER, PRIMARY KEY (chat_id, user_id))")
    return c


def level_of(total):
    """누적 채팅수 -> 레벨 번호(0부터)"""
    lv = 0
    for i, (need, _, _) in enumerate(LEVELS):
        if total >= need:
            lv = i
    return lv


def bump(chat_id, user_id):
    """채팅 1회를 누적한다. 승급했으면 (새 레벨 번호, 누적수), 아니면 None. chatstats.add 다음에 부른다(오늘 채팅이 이미 합계에 들어 있음)."""
    with _conn() as c:
        row = c.execute("SELECT total FROM lvl WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()
        if row is None:  # 처음이면 지금까지의 모든 채팅 합계로 시작
            total = c.execute("SELECT COALESCE(SUM(n), 0) FROM counts WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()[0]
            before = total - 1
            c.execute("INSERT INTO lvl VALUES (?,?,?)", (chat_id, user_id, total))
        else:
            before, total = row[0], row[0] + 1
            c.execute("UPDATE lvl SET total=? WHERE chat_id=? AND user_id=?", (total, chat_id, user_id))
    new, old = level_of(total), level_of(max(before, 0))
    return (new, total) if new > old else None


def get_total(chat_id, user_id):
    with _conn() as c:
        row = c.execute("SELECT total FROM lvl WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()
        if row:
            return row[0]
        return c.execute("SELECT COALESCE(SUM(n), 0) FROM counts WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()[0]


def badge(chat_id, user_id):
    """'🔥열혈팬' 같은 짧은 표시"""
    _, name, icon = LEVELS[level_of(get_total(chat_id, user_id))]
    return f"{icon}{name}"


def badges(chat_id, user_ids):
    return {uid: badge(chat_id, uid) for uid in user_ids}


def announce_text(name, level, total):
    _, title, icon = LEVELS[level]
    return f"🎉 {name}님이 {icon}{title}(Lv.{level + 1})로 승급했어요! 🎉\n🦊 누적 채팅 {total}회, 축하합니다!"


async def my_level(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    if not u or u.is_bot:
        return
    chat_id = update.effective_chat.id
    total = get_total(chat_id, u.id)
    lv = level_of(total)
    _, title, icon = LEVELS[lv]
    lines = [f"🦊 {_display_name(u)}님의 레벨 🦊", "", f"🦊 {icon}{title} (Lv.{lv + 1})", f"🦊 누적 채팅 {total}회"]
    if lv + 1 < len(LEVELS):
        need, nt, ni = LEVELS[lv + 1]
        lines.append(f"🦊 다음 {ni}{nt}까지 {need - total}회 남았어요")
    else:
        lines.append("🦊 최고 레벨이에요!")
    lines += ["", "🦊 칭호표", " → ".join(f"{i}{t}({n}회~)" for n, t, i in LEVELS)]
    text = "\n".join(lines)
    await update.message.reply_text(text, entities=_decorate(text))


def register(app, decorate, display_name):
    global _decorate, _display_name
    _decorate, _display_name = decorate, display_name
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(레벨|내레벨|내 레벨|칭호)\s*$"), my_level))
