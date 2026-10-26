"""게임 관리 패널: 그룹방에서 관리자가 '게임관리'(또는 /game)를 입력하면 퀴즈·승부 예측을 버튼으로 켜고 끈다."""
import logging

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

import chatstats
import flash
import predict
import today
import quiz
import settings

log = logging.getLogger("gamepanel")
_decorate = None


ROOMS = [("result_chat", "결과방"), ("control_chat", "컨트롤 그룹"), ("menuloop.chat", "메뉴 게시 방")]


def target_room(chat):
    """그룹에서 열면 그 방, 1:1 대화에서 열면 정해 둔 방(없으면 알려진 방 중 첫 번째)"""
    if chat.type != "private":
        return chat.id
    v = settings.get("game.chat")
    if v:
        return int(v)
    for key, _ in ROOMS:
        if settings.get(key):
            return int(settings.get(key))
    return None


def _status(chat_id):
    q, p = quiz.cfg(), predict.cfg()
    qon = q["on"] and q["chat"] == chat_id
    pon = p["on"] and p["chat"] == chat_id
    return qon, pon, q, p


def screen(chat_id, private=False):
    if chat_id is None:
        return "🦊 게임 관리 🦊\n\n방이 아직 정해지지 않았어요. 결과방이나 컨트롤 그룹을 먼저 정해 주세요.", M([[B("닫기", callback_data="gp_close")]])
    qon, pon, q, p = _status(chat_id)
    f = flash.cfg()
    fon = f["on"] and f["chat"] == chat_id
    t = today.cfg()
    ton = t["on"] and t["chat"] == chat_id
    text = ("🦊 게임 관리 🦊\n\n"
            f"🦊 오늘의 퀴즈: {'켜짐' if qon else '꺼짐'}" + (f" (매일 {q['post']}시 올리고 {q['reveal']}시 발표)" if qon else "") + "\n"
            f"🦊 승부 예측: {'켜짐' if pon else '꺼짐'}" + (f" (매일 {p['hour']}시 이후 자동)" if pon else "") + "\n" +
            f"🦊 경기 종료 속보: {'켜짐' if fon else '꺼짐'}" + "\n" +
            f"🦊 이번주 빅경기 카드: {'켜짐' if ton else '꺼짐'}" + (f" (매주 월요일 {t['hour']}시)" if ton else "") + "\n\n" +
            ("아래 방에서 진행돼요. 방을 바꾸려면 방 이름 버튼을 누르세요." if private else "관리자만 누를 수 있어요. 켜면 이 방에서 진행돼요."))
    rows = [[B("퀴즈 끄기" if qon else "퀴즈 켜기", callback_data="gp_qtoggle"), B("퀴즈 지금 올리기", callback_data="gp_qnow")],
            [B("퀴즈 정답 발표", callback_data="gp_qreveal")],
            [B("예측 끄기" if pon else "예측 켜기", callback_data="gp_ptoggle"), B("예측 지금 올리기", callback_data="gp_pnow")],
            [B("속보 끄기" if fon else "속보 켜기", callback_data="gp_ftoggle")],
            [B("빅경기 끄기" if ton else "빅경기 켜기", callback_data="gp_ttoggle"), B("빅경기 지금 올리기", callback_data="gp_tnow")],
            [B("닫기", callback_data="gp_close")]]
    if private:
        rooms = [B(("✔ " if settings.get(k) and int(settings.get(k)) == chat_id else "") + label, callback_data=f"gp_room_{k}")
                 for k, label in ROOMS if settings.get(k)]
        if rooms:
            rows.insert(0, rooms)
    return text, M(rows)


async def open_panel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not settings.is_admin(update.effective_user.id):
        return
    private = chat.type == "private"
    text, markup = screen(target_room(chat), private)
    msg = await update.message.reply_text(text, entities=_decorate(text), reply_markup=markup)


async def press(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    u, chat = q.from_user, q.message.chat
    private = chat.type == "private"
    room = target_room(chat)
    if not settings.is_admin(u.id):
        await q.answer("관리자만 누를 수 있어요.", show_alert=True)
        return
    act = q.data[3:]
    note = None
    try:
        if act == "close":
            await q.answer()
            await q.message.delete()
            return
        if act.startswith("room_"):
            key = act[5:]
            if key in dict(ROOMS) and settings.get(key):
                settings.set_("game.chat", settings.get(key))
                room = int(settings.get(key))
                note = "방을 바꿨어요"
        elif room is None:
            note = "방이 정해지지 않았어요"
        elif act == "qtoggle":
            qon, *_ = _status(room)
            if qon:
                settings.set_("quiz.on", "0")
            else:
                settings.set_("quiz.chat", str(room)); settings.set_("quiz.on", "1")
            settings.log_change(u.id, u.full_name, f"오늘의 퀴즈를 {'껐어요' if qon else '켰어요'}")
            note = "퀴즈를 껐어요" if qon else "퀴즈를 켰어요"
        elif act == "ptoggle":
            _, pon, *_ = _status(room)
            if pon:
                settings.set_("predict.on", "0")
            else:
                settings.set_("predict.chat", str(room)); settings.set_("predict.on", "1")
            settings.log_change(u.id, u.full_name, f"승부 예측을 {'껐어요' if pon else '켰어요'}")
            note = "예측을 껐어요" if pon else "예측을 켰어요"
        elif act == "ftoggle":
            f = flash.cfg()
            fon = f["on"] and f["chat"] == room
            settings.delete("flash.init")  # 켜고 끌 때마다 기준선을 새로 잡아, 이미 끝난 경기는 올리지 않는다
            if fon:
                settings.set_("flash.on", "0")
            else:
                settings.set_("flash.chat", str(room)); settings.set_("flash.on", "1")
            settings.log_change(u.id, u.full_name, f"경기 종료 속보를 {'껐어요' if fon else '켰어요'}")
            note = "속보를 껐어요" if fon else "속보를 켰어요 (지금부터 끝나는 경기만 올라와요)"
        elif act == "ttoggle":
            t = today.cfg()
            ton = t["on"] and t["chat"] == room
            if ton:
                settings.set_("today.on", "0")
            else:
                settings.set_("today.chat", str(room)); settings.set_("today.on", "1")
            settings.log_change(u.id, u.full_name, f"이번주 빅경기 카드를 {'껐어요' if ton else '켰어요'}")
            note = "빅경기 카드를 껐어요" if ton else f"빅경기 카드를 켰어요 (매주 월요일 {t['hour']}시)"
        elif act == "tnow":
            note = "빅경기 카드를 올렸어요" if await today.post_today(ctx.bot, room, force=True) else "올릴 경기가 없어요"
        elif act == "qnow":
            note = "퀴즈를 올렸어요" if await quiz.post_quiz(ctx.bot, room) else "오늘 퀴즈는 이미 올라갔어요"
        elif act == "qreveal":
            note = "정답을 발표했어요" if await quiz.reveal(ctx.bot, room, chatstats.today()) else "발표할 퀴즈가 없거나 이미 발표했어요"
        elif act == "pnow":
            note = "예측을 올렸어요" if await predict.post_prediction(ctx.bot, room) else "올릴 수 있는 경기를 못 찾았어요 (30분 뒤~18시간 안 경기)"
    except Exception:
        log.exception("게임 관리 처리 실패 (%s)", act)
        note = "처리하지 못했어요. 잠시 후 다시 눌러 주세요."
    await q.answer(note or "", show_alert=False)
    text, markup = screen(room, private)
    try:
        await q.edit_message_text(text, entities=_decorate(text), reply_markup=markup)
    except Exception:
        pass  # 내용이 같아 바뀐 게 없으면 무시


def register(app, decorate):
    global _decorate
    _decorate = decorate
    app.add_handler(CallbackQueryHandler(press, pattern=r"^gp_"))
    app.add_handler(CommandHandler("game", open_panel))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(게임관리|게임 관리|게임)\s*$"), open_panel))
