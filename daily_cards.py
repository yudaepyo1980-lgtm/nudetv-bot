"""하루 콘텐츠 자동 게시: 07:00 어제 결과 카드 · 12:00 승부 예측 투표 · 17:00 오늘 중계 편성표 카드 ·
경기 중 골이 나면 글 하나를 고쳐 스코어 갱신 · 경기 끝나면 결과 요약 글.
방과 켜기/끄기는 /cards 명령(소유자)으로 정한다. 경기 데이터는 flashscore 피드를 쓴다."""
import asyncio
import io
import logging
import os
import time
from datetime import datetime, timedelta

import httpx
from PIL import Image, ImageDraw, ImageFont

import alerts
import flashscore
import settings

log = logging.getLogger("daily_cards")
KST = flashscore.KST
FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
SPORT = "football"
# 카드 시안 색
BG, PANEL, TEXT, SUB, ACCENT = (15, 20, 33), (28, 38, 58), (235, 240, 250), (140, 155, 180), (255, 176, 32)
SLOTS = {"result": (7, 0), "poll": (12, 0), "sched": (17, 0)}
MAX_ROWS = 7


def _k(name):
    return f"dailycards.{name}"


def state():
    chat = settings.get(_k("chat"))
    return {"on": settings.get(_k("on")) == "1", "chat": int(chat) if chat else None}


# ---------- 데이터 ----------
async def _games(day_offset):
    """day_offset: -1 어제, 0 오늘. 주요 리그만 (flashscore._is_major) 리그 순서대로 [(리그명, [경기])]"""
    url = flashscore.FEED.replace("_0_9", f"_{day_offset}_9").format(sport=flashscore.SPORT_ID[SPORT])
    async with httpx.AsyncClient(timeout=20, headers=flashscore.HEADERS) as c:
        r = await c.get(url)
        r.raise_for_status()
    leagues = sorted(flashscore._parse(r.text), key=flashscore._rank)
    return [(lg["name"], sorted(lg["games"], key=lambda g: int(g["AD"]))) for lg in leagues if flashscore._is_major(lg)]


def _flat(leagues, finished=None):
    out = []
    for name, games in leagues:
        for g in games:
            if finished is True and g.get("AB") != "3":
                continue
            out.append((name, g))
    return out


# ---------- 카드 그리기 ----------
NOTO = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
NOTO_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def _font(size, bold=False):
    if not os.path.exists(FONT) and os.path.exists(NOTO):   # 리눅스(깃허브 실행): 노토 산스 CJK 한국어
        return ImageFont.truetype(NOTO_BOLD if bold else NOTO, size, index=1)
    try:
        return ImageFont.truetype(FONT, size, index=6 if bold else 0)
    except Exception:
        return ImageFont.truetype(FONT, size)


def _fit(draw, text, font, width):
    while text and draw.textlength(text, font=font) > width:
        text = text[:-1]
    return text


def _card(title, sub, rows):
    """rows: [(왼쪽 텍스트, 가운데 텍스트, 오른쪽 텍스트)] 가운데는 점수/시각. 1080 폭 PNG 바이트."""
    w, pad, row_h = 1080, 48, 96
    head_h = 190
    height = head_h + max(len(rows), 1) * (row_h + 14) + 110
    im = Image.new("RGB", (w, height), BG)
    d = ImageDraw.Draw(im)
    d.text((pad, 48), "황소TV", font=_font(40, True), fill=ACCENT)
    d.text((pad, 104), title, font=_font(52, True), fill=TEXT)
    d.text((w - pad, 66), sub, font=_font(30), fill=SUB, anchor="ra")
    y = head_h
    for left, mid, right in rows:
        d.rounded_rectangle((pad, y, w - pad, y + row_h), 22, fill=PANEL)
        d.text((w // 2, y + row_h // 2), mid, font=_font(44, True), fill=TEXT, anchor="mm")
        f = _font(34)
        d.text((pad + 30, y + row_h // 2), _fit(d, left, f, 380), font=f, fill=TEXT, anchor="lm")
        d.text((w - pad - 30, y + row_h // 2), _fit(d, right, f, 380), font=f, fill=TEXT, anchor="rm")
        y += row_h + 14
    if not rows:
        d.text((w // 2, y + 40), "해당하는 경기가 없습니다", font=_font(36), fill=SUB, anchor="mm")
    d.text((w // 2, height - 52), "전체 경기와 실시간 스코어는 봇 메뉴에서", font=_font(28), fill=SUB, anchor="mm")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf


def _league_rows(leagues, finished):
    """리그 제목 줄을 만들지 않고 경기 줄만. 한 장에 MAX_ROWS 줄까지(주요 리그 순서)."""
    rows, shown = [], []
    for name, g in _flat(leagues, True if finished else None):
        if len(rows) >= MAX_ROWS:
            break
        home, away = g.get("AE", "?"), g.get("AF", "?")
        if finished:
            mid = f"{g.get('AG', '-')} : {g.get('AH', '-')}"
        else:
            mid = datetime.fromtimestamp(int(g["AD"]), KST).strftime("%H:%M")
        rows.append((home, mid, away))
        shown.append(name)
    return rows, shown


def _league_line(shown):
    seen = []
    for n in shown:
        if n not in seen:
            seen.append(n)
    return " · ".join(n.split(": ", 1)[-1] for n in seen[:3])


# ---------- 게시 ----------
async def post_result(bot, chat):
    lg = await _games(-1)
    rows, shown = _league_rows(lg, True)
    day = (datetime.now(KST) - timedelta(days=1)).strftime("%m.%d")
    img = _card("어제 경기 결과", day, rows)
    cap = f"🏁 어제 경기 결과\n{_league_line(shown)}\n\n전체 결과는 봇 메뉴 '스코어'에서 확인하세요 👇" if rows else "🏁 어제는 주요 경기가 없었어요."
    return await bot.send_photo(chat, img, caption=cap)


async def post_poll(bot, chat):
    """오늘 주요 경기 중 아직 시작 전인 첫 경기로 승부 예측 투표(익명)."""
    lg = await _games(0)
    now = time.time()
    cand = [(n, g) for n, g in _flat(lg) if g.get("AB") == "1" and int(g["AD"]) > now]
    if not cand:
        return None
    name, g = cand[0]
    t = datetime.fromtimestamp(int(g["AD"]), KST).strftime("%H:%M")
    q = f"오늘의 승부 예측 · {g['AE']} vs {g['AF']} ({t})"
    return await bot.send_poll(chat, q[:300], [f"{g['AE']} 승", "무승부", f"{g['AF']} 승"], is_anonymous=True)


async def post_sched(bot, chat):
    lg = await _games(0)
    rows, shown = _league_rows(lg, False)
    day = datetime.now(KST).strftime("%m.%d")
    img = _card("오늘 경기 편성표", day, rows)
    cap = f"📺 오늘 경기\n{_league_line(shown)}\n\n실시간 스코어는 봇 메뉴 '스코어'에서 👇" if rows else "📺 오늘은 주요 경기가 없어요."
    return await bot.send_photo(chat, img, caption=cap)


def _live_text(g):
    h, a = g.get("AE", "?"), g.get("AF", "?")
    return f"🔴 LIVE\n{h}  {g.get('AG', '0')} : {g.get('AH', '0')}  {a}\n\n🕒 {datetime.now(KST).strftime('%H:%M')} 기준 · 골이 나면 이 글이 바뀝니다"


def _final_text(g):
    h, a = g.get("AE", "?"), g.get("AF", "?")
    return f"🏁 경기 종료\n{h}  {g.get('AG', '0')} : {g.get('AH', '0')}  {a}"


async def live_tick(bot, chat):
    """하루 한 경기를 정해 (오늘 주요 경기 중 가장 이른 것) 글 하나를 시작하고, 점수가 바뀔 때마다 고친다. 끝나면 종료 글로 바꾼다."""
    today = datetime.now(KST).strftime("%Y-%m-%d")
    if settings.get(_k("live_day")) != today:
        lg = await _games(0)
        cand = [g for _, g in _flat(lg) if g.get("AB") in ("1", "2")]
        if not cand:
            return
        g = cand[0]
        settings.set_(_k("live_day"), today)
        settings.set_(_k("live_id"), g["AA"])
        settings.delete(_k("live_msg"))
        settings.delete(_k("live_score"))
        settings.set_(_k("live_done"), "0")
    if settings.get(_k("live_done")) == "1":
        return
    lg = await _games(0)
    g = next((g for _, g in _flat(lg) if g["AA"] == settings.get(_k("live_id"))), None)
    if not g:
        return
    status, score = g.get("AB"), f"{g.get('AG')}:{g.get('AH')}"
    msg_id = settings.get(_k("live_msg"))
    if status == "2" and not msg_id:
        m = await bot.send_message(chat, _live_text(g))
        settings.set_(_k("live_msg"), str(m.message_id))
        settings.set_(_k("live_score"), score)
    elif status == "2" and score != settings.get(_k("live_score")):
        await bot.edit_message_text(_live_text(g), chat, int(msg_id))
        settings.set_(_k("live_score"), score)
    elif status == "3":
        if msg_id:
            await bot.edit_message_text(_final_text(g), chat, int(msg_id))
        else:
            await bot.send_message(chat, _final_text(g))
        settings.set_(_k("live_done"), "1")


# ---------- 반복 ----------
async def _run(bot, name, fn, chat):
    try:
        await fn(bot, chat)
    except Exception as e:
        log.exception("%s 게시 실패", name)
        await alerts.notify(bot, f"🔴 하루 콘텐츠({name}) 실패\n{type(e).__name__}: {alerts._clean(e)}", key=f"dailycards_fail_{name}")


async def loop(bot):
    await asyncio.sleep(60)
    senders = {"result": post_result, "poll": post_poll, "sched": post_sched}
    while True:
        s = state()
        if s["on"] and s["chat"]:
            now = datetime.now(KST)
            for name, (hh, mm) in SLOTS.items():
                key = _k(f"last_{name}")
                due = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                # 정시 이후 30분 안에서만 올림(봇이 꺼져 있다 켜져도 한참 뒤에 올리지 않음), 하루 한 번
                if due <= now < due + timedelta(minutes=30) and settings.get(key) != now.strftime("%Y-%m-%d"):
                    settings.set_(key, now.strftime("%Y-%m-%d"))
                    await _run(bot, name, senders[name], s["chat"])
            await _run(bot, "live", live_tick, s["chat"])
        await asyncio.sleep(60)


# ---------- 명령 ----------
HELP = ("하루 콘텐츠 게시 설정\n"
        "/cards room  — 이 그룹을 게시 방으로 (채널이면 /cards room @채널이름)\n"
        "/cards on · /cards off — 켜기/끄기\n"
        "/cards now result|poll|sched — 지금 바로 한 번 올리기\n"
        "/cards — 현재 상태")


async def cards_cmd(update, ctx):
    import admin  # 순환 import 방지: 명령이 실행될 때만 불러옴
    chat, user = update.effective_chat, update.effective_user
    if not await admin.can_admin(ctx.bot, user, chat):
        return
    s, args = state(), ctx.args
    if not args:
        await update.message.reply_text(f"상태: {'켜짐' if s['on'] else '꺼짐'} · 방: {s['chat'] or '정해지지 않음'}\n\n{HELP}")
    elif args[0] == "room":
        target = chat
        if len(args) > 1:
            try:
                target = await ctx.bot.get_chat(int(args[1]) if args[1].lstrip("-").isdigit() else args[1])
            except Exception:
                await update.message.reply_text("그 방을 찾지 못했어요. 봇을 먼저 초대했는지 확인해 주세요.")
                return
        elif chat.type == "private":
            await update.message.reply_text("그룹에서 보내거나 /cards room @채널이름 으로 보내 주세요.")
            return
        settings.set_(_k("chat"), str(target.id))
        settings.log_change(user.id, user.full_name, f"하루 콘텐츠 게시 방을 '{target.title or target.id}'(으)로 정했어요")
        await update.message.reply_text(f"✅ '{target.title or target.id}' 방으로 정했어요. 켜려면 /cards on")
    elif args[0] in ("on", "off"):
        if args[0] == "on" and not s["chat"]:
            await update.message.reply_text("먼저 /cards room 으로 방을 정해 주세요.")
            return
        settings.set_(_k("on"), "1" if args[0] == "on" else "0")
        settings.log_change(user.id, user.full_name, f"하루 콘텐츠 게시를 {'켰' if args[0] == 'on' else '껐'}어요")
        await update.message.reply_text("▶️ 켰어요. 정해진 시각(07:00 결과 · 12:00 투표 · 17:00 편성표)에 올라가요." if args[0] == "on" else "⏹ 껐어요.")
    elif args[0] == "now" and len(args) > 1 and args[1] in ("result", "poll", "sched"):
        if not s["chat"]:
            await update.message.reply_text("먼저 /cards room 으로 방을 정해 주세요.")
            return
        fn = {"result": post_result, "poll": post_poll, "sched": post_sched}[args[1]]
        m = await fn(ctx.bot, s["chat"])
        await update.message.reply_text("올렸어요." if m else "올릴 경기가 없어요.")
    else:
        await update.message.reply_text(HELP)


def register(app):
    from telegram.ext import CommandHandler
    app.add_handler(CommandHandler("cards", cards_cmd))
