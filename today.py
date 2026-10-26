"""오늘의 경기 카드: 매일 아침 오늘의 주요 경기 일정을 카드 한 장(과 글)으로 방에 올린다. 기본은 꺼져 있고 /game 패널 버튼으로 켠다."""
import asyncio
import io
import logging
import random
from datetime import datetime

from PIL import Image, ImageDraw, ImageFilter

import chatstats
import fortune
import predict
import rankcard
import settings

log = logging.getLogger("today")
_decorate = None
POST_HOUR = 9
MAX_ROWS = 8
MAX_PER_LEAGUE = 3
DAYS = "월화수목금토일"
SPORT_COLOR = {"football": (70, 140, 240), "baseball": (235, 80, 80), "basketball": (245, 150, 50), "volleyball": (60, 190, 110)}


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS today_sent (day TEXT, chat_id INTEGER, PRIMARY KEY (day, chat_id))")
    return c


def cfg():
    chat = settings.get("today.chat")
    return {"on": settings.get("today.on") == "1", "chat": int(chat) if chat else None,
            "hour": int(settings.get("today.hour", str(POST_HOUR)))}


async def pick_games(day=None):
    """오늘 아직 끝나지 않은 인기 리그 경기 중 리그별 최대 3개, 전체 8개까지(리그 순서, 시간 순서)"""
    day = day or chatstats.today()
    games = await predict.fetch_games(day, day)
    games = [g for g in games if g.get("gameDate") == day and g.get("categoryId") in fortune.POPULAR
             and g.get("statusCode") in ("BEFORE", "STARTED", "READY") and not g.get("cancel") and not g.get("timeTbd")]
    rank = lambda g: predict.PRIORITY.index(g["categoryId"]) if g["categoryId"] in predict.PRIORITY else 99
    games.sort(key=lambda g: (rank(g), g["gameDateTime"]))
    per, out = {}, []
    for g in games:
        if per.get(g["categoryId"], 0) >= MAX_PER_LEAGUE:
            continue
        per[g["categoryId"]] = per.get(g["categoryId"], 0) + 1
        out.append(g)
    out = out[:MAX_ROWS]
    out.sort(key=lambda g: g["gameDateTime"])  # 카드에서는 시간 순서로 보여 준다
    return out, len(games)


def caption(games, total):
    now = datetime.now(chatstats.KST)
    lines = [f"🦊 오늘의 경기 {now.strftime('%m/%d')}({DAYS[now.weekday()]}) 🦊", ""]
    lines += [f"🦊 {g['gameDateTime'][11:16]} {g['homeTeamName']} vs {g['awayTeamName']}" for g in games]
    if total > len(games):
        lines += ["", f"🦊 그 밖에 인기 리그 경기가 {total - len(games)}개 더 있어요. 스코어 메뉴에서 확인하세요!"]
    return "\n".join(lines)


def render(games, total):
    now = datetime.now(chatstats.KST)
    W = 1024
    rowh, top = 70, 190
    H = top + len(games) * rowh + 96
    rnd = random.Random(4)
    img = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(8 + 12 * t), int(14 + 20 * t), int(42 + 34 * t), 255))
    bk = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bk)
    for _ in range(40):
        x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.randint(6, 24)
        bd.ellipse([x - r, y - r, x + r, y + r], fill=rnd.choice([(255, 220, 130), (120, 200, 255), (90, 230, 160)]) + (rnd.randint(25, 70),))
    img.alpha_composite(bk.filter(ImageFilter.GaussianBlur(5)))

    def text(xy, t, size, fill, anchor="mm", glow=None):
        f = rankcard._font(size)
        if glow:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(lay).text(xy, t, font=f, fill=glow + (255,), anchor=anchor)
            img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(8)))
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).text(xy, t, font=f, fill=255, anchor=anchor)
        ob = Image.new("RGBA", (W, H), (4, 10, 24, 0))
        ob.putalpha(m.filter(ImageFilter.MaxFilter(7)))
        img.alpha_composite(ob)
        ImageDraw.Draw(img).text(xy, t, font=f, fill=fill, anchor=anchor)

    isz = 52
    tw = rankcard._font(48).getlength("누드") + rankcard._font(48).getlength("TV")
    x0 = (W - (isz + 12 + tw)) / 2
    img.alpha_composite(rankcard._tv_icon(isz), (int(x0), 22))
    text((x0 + isz + 12, 50), "누드", 48, (255, 255, 255), "lm")
    text((x0 + isz + 12 + rankcard._font(48).getlength("누드"), 50), "TV", 48, rankcard.GREEN, "lm", glow=rankcard.GREEN)
    text((W // 2, 112), f"오늘의 경기  {now.strftime('%m/%d')}({DAYS[now.weekday()]})", 40, (255, 236, 150), glow=(255, 160, 40))
    text((W // 2, 158), f"주요 경기 {len(games)}개" + (f" (그 밖에 {total - len(games)}개)" if total > len(games) else ""), 24, (170, 205, 245))
    for i, g in enumerate(games):
        y = top + i * rowh
        row = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(row).rounded_rectangle([40, y, W - 40, y + rowh - 10], radius=20, fill=(14, 36, 80, 215), outline=(80, 150, 220, 255), width=2)
        img.alpha_composite(row)
        col = SPORT_COLOR.get(g.get("superCategoryId"), (150, 150, 200))
        pill = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(pill).rounded_rectangle([56, y + 10, 232, y + rowh - 20], radius=14, fill=col + (255,))
        img.alpha_composite(pill)
        name = g["categoryName"]
        size = 24
        while size > 14 and rankcard._font(size).getlength(name) > 160:
            size -= 1
        text((144, y + 30), name, size, (255, 255, 255))
        text((290, y + 30), g["gameDateTime"][11:16], 34, (255, 236, 150))
        match = f"{g['homeTeamName']} vs {g['awayTeamName']}"
        size = 32
        while size > 18 and rankcard._font(size).getlength(match) > 600:
            size -= 2
        text((640, y + 30), match, size, (255, 255, 255))
    text((W // 2, H - 44), "경기 시작 전에 방에서 응원 한마디! 스코어와 관심 팀은 메뉴에서 확인하세요.", 20, (150, 165, 205))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


async def post_today(bot, chat_id, force=False):
    """카드를 올린다. 올릴 경기가 없거나 오늘 이미 올렸으면 None"""
    with _conn() as c:
        if not force and c.execute("SELECT 1 FROM today_sent WHERE day=? AND chat_id=?", (chatstats.today(), chat_id)).fetchone():
            return None
    games, total = await pick_games()
    if not games:
        return None
    text = caption(games, total)
    try:
        card = await asyncio.to_thread(render, games, total)
        msg = await bot.send_photo(chat_id, card, caption=text[:1020], caption_entities=_decorate(text[:1020]))
    except Exception:
        log.exception("오늘의 경기 카드 실패, 글로 대체")
        msg = await bot.send_message(chat_id, text, entities=_decorate(text))
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO today_sent VALUES (?,?)", (chatstats.today(), chat_id))
    return msg


async def loop(bot):
    await asyncio.sleep(70)
    while True:
        try:
            c = cfg()
            now = datetime.now(chatstats.KST)
            if c["on"] and c["chat"] and c["hour"] <= now.hour < 20:
                await post_today(bot, c["chat"])
        except Exception:
            log.exception("오늘의 경기 카드 처리 실패")
        await asyncio.sleep(120)


def register(decorate):
    global _decorate
    _decorate = decorate
