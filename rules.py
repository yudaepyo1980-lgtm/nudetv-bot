"""방 규칙 자동 안내: 새로 들어온 사람에게 규칙을 보여 주고 '확인했어요' 버튼을 받는다. 입장한 본인만 누를 수 있다.
규칙 문구는 관리자가 /setrules 로 바꾼다. 방에서 '규칙'을 입력하면 언제든 다시 볼 수 있다."""
import asyncio
import logging
import time

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

import chatstats
import settings

log = logging.getLogger("rules")
DEFAULT_RULES = (
    "1. 서로 존중해 주세요. 욕설과 비방은 삼가요.\n"
    "2. 외부 광고와 링크 도배는 삭제될 수 있어요.\n"
    "3. 문의와 제안은 메뉴의 1:1 문의를 이용해 주세요."
)
CLEAN_AFTER = 10 * 60  # 안내 글(확인 완료로 바뀐 것 포함)은 이 시간 뒤에 지워 방이 어지러워지지 않게 함

_decorate = None
_tasks = set()


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS rules_ok (chat_id INTEGER, user_id INTEGER, ts REAL, PRIMARY KEY (chat_id, user_id))")
    return c


def rules_text():
    return settings.get("rules.text") or DEFAULT_RULES


def _intro(name):
    return f"🦊 {name}님, 방 규칙을 확인해 주세요! 🦊\n\n{rules_text()}\n\n아래 버튼을 눌러 확인해 주세요 👇"


async def _clean_later(msg):
    await asyncio.sleep(CLEAN_AFTER)
    try:
        await msg.delete()
    except Exception:
        pass  # 이미 확인되어 글이 바뀌었거나 지워진 경우


async def send_rules(chat, user):
    """입장한 사람 한 명에게 규칙 안내와 확인 버튼을 보낸다."""
    name = user.full_name
    text = _intro(name)
    markup = InlineKeyboardMarkup([[InlineKeyboardButton("✅ 확인했어요", callback_data=f"rules_ok_{user.id}")]])
    msg = await chat.send_message(text, entities=_decorate(text), reply_markup=markup)
    t = asyncio.create_task(_clean_later(msg))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return msg


async def confirm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    uid = int(q.data.rsplit("_", 1)[1])
    if q.from_user.id != uid:
        await q.answer("입장하신 분만 누를 수 있어요 🙂", show_alert=False)
        return
    await q.answer("확인 완료! 즐거운 시간 보내세요 🎉")
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO rules_ok VALUES (?,?,?)", (q.message.chat.id, uid, time.time()))
    text = f"✅ {q.from_user.full_name}님 규칙 확인 완료! 즐거운 시간 보내세요 🦊"
    try:
        await q.edit_message_text(text, entities=_decorate(text))
    except Exception:
        log.exception("규칙 확인 글 수정 실패")


async def show_rules(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = f"🦊 방 규칙 🦊\n\n{rules_text()}"
    await update.message.reply_text(text, entities=_decorate(text))


async def setrules(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """/setrules 규칙 문구(여러 줄 가능)  또는  /setrules reset"""
    if not settings.is_admin(update.effective_user.id):
        return
    body = update.message.text.split(None, 1)
    if len(body) < 2:
        await update.message.reply_text("사용법: /setrules 규칙 문구 (여러 줄 가능)\n되돌리기: /setrules reset\n\n지금 규칙:\n" + rules_text())
        return
    if body[1].strip().lower() == "reset":
        settings.delete("rules.text")
        await update.message.reply_text("기본 규칙으로 되돌렸어요.")
        return
    settings.set_("rules.text", body[1].strip()[:800])
    settings.log_change(update.effective_user.id, update.effective_user.full_name, "방 규칙 문구를 바꿨어요")
    await update.message.reply_text("방 규칙을 바꿨어요. 새로 들어오는 분부터 이 문구가 나가요.")


def register(app, decorate):
    global _decorate
    _decorate = decorate
    app.add_handler(CallbackQueryHandler(confirm, pattern=r"^rules_ok_\d+$"))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(규칙|방규칙|방 규칙)\s*$"), show_rules))
    app.add_handler(CommandHandler("setrules", setrules))
