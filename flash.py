"""경기 종료 속보: 인기 리그 경기가 끝나면 결과 카드(스코어, 승자 강조)와 한 줄 요약을 방에 자동으로 올린다.
기본은 꺼져 있고 /game(게임관리) 패널의 버튼으로 켠다. 켜는 순간 이미 끝난 경기는 올리지 않고(기준선), 그 뒤에 끝나는 경기만 올린다."""
import asyncio
import io
import logging
import time
from datetime import datetime, timedelta

import httpx
from PIL import Image, ImageDraw, ImageFilter
from telegram.ext import Application

import chatstats
import fortune
import predict
import rankcard
import settings

log = logging.getLogger("flash")
_decorate = None
_emblems = {}
MAX_PER_CYCLE = 3   # 한 번에 너무 많이 올리지 않는다
MAX_PER_DAY = 12


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS flash_sent (game_id TEXT PRIMARY KEY, day TEXT, posted INTEGER)")
    return c


def cfg():
    chat = settings.get("flash.chat")
    return {"on": settings.get("flash.on") == "1", "chat": int(chat) if chat else None, "init": settings.get("flash.init") == "1"}


def summary(g):
    home, away, hs, as_ = g["homeTeamName"], g["awayTeamName"], g["homeTeamScore"], g["awayTeamScore"]
    w = g.get("winner")
    if w == "HOME":
        return f"{home}, {away}에 승리! ({hs}:{as_})"
    if w == "AWAY":
        return f"{away}, {home}에 승리! ({as_}:{hs})"
    return f"{home}과 {away}, {hs}:{as_} 무승부로 마무리!"


def caption(g):
    return f"🦊 경기 종료 🦊\n\n🦊 {g['categoryName']}\n🦊 {g['homeTeamName']} {g['homeTeamScore']} : {g['awayTeamScore']} {g['awayTeamName']}\n🦊 {summary(g)}"


async def _emblem(url):
    if not url:
        return None
    if url in _emblems:
        return _emblems[url]
    try:
        async with httpx.AsyncClient(timeout=6) as c:
            r = await c.get(url)
        im = Image.open(io.BytesIO(r.content)).convert("RGBA") if r.status_code == 200 else None
    except Exception:
        im = None
    _emblems[url] = im
    return im


def render(g, home_img, away_img):
    W, H = 1024, 576
    import random
    rnd = random.Random(3)
    img = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(8 + 12 * t), int(14 + 20 * t), int(42 + 34 * t), 255))
    bk = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bk)
    for _ in range(36):
        x, y, r = rnd.randint(0, W), rnd.randint(0, int(H * 0.8)), rnd.randint(8, 28)
        bd.ellipse([x - r, y - r, x + r, y + r], fill=rnd.choice([(255, 220, 130), (120, 200, 255), (90, 230, 160)]) + (rnd.randint(30, 80),))
    img.alpha_composite(bk.filter(ImageFilter.GaussianBlur(5)))
    pl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(pl)
    pd.rectangle([0, int(H * 0.86), W, H], fill=(16, 70, 52, 110))
    img.alpha_composite(pl)

    def text(xy, t, size, fill, anchor="mm", glow=None):
        f = rankcard._font(size)
        if glow:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(lay).text(xy, t, font=f, fill=glow + (255,), anchor=anchor)
            img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(9)))
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).text(xy, t, font=f, fill=255, anchor=anchor)
        ob = Image.new("RGBA", (W, H), (4, 10, 24, 0))
        ob.putalpha(m.filter(ImageFilter.MaxFilter(7)))
        img.alpha_composite(ob)
        ImageDraw.Draw(img).text(xy, t, font=f, fill=fill, anchor=anchor)

    isz = 44
    tw = rankcard._font(40).getlength("누드") + rankcard._font(40).getlength("TV")
    x0 = (W - (isz + 10 + tw)) / 2
    img.alpha_composite(rankcard._tv_icon(isz), (int(x0), 16))
    text((x0 + isz + 10, 38), "누드", 40, (255, 255, 255), "lm")
    text((x0 + isz + 10 + rankcard._font(40).getlength("누드"), 38), "TV", 40, rankcard.GREEN, "lm", glow=rankcard.GREEN)
    text((W // 2, 92), f"{g['categoryName']}  경기 종료", 30, (255, 236, 150), glow=(255, 160, 40))

    w = g.get("winner")
    for side, cx, im, name, score in (("HOME", 210, home_img, g["homeTeamName"], g["homeTeamScore"]),
                                      ("AWAY", W - 210, away_img, g["awayTeamName"], g["awayTeamScore"])):
        dim = w in ("HOME", "AWAY") and w != side
        if im:
            e = im.resize((170, 170), Image.LANCZOS)
            if dim:
                a = e.split()[3].point(lambda v: int(v * 0.5))
                e.putalpha(a)
            img.alpha_composite(e, (cx - 85, 150))
        else:
            ImageDraw.Draw(img).ellipse([cx - 80, 155, cx + 80, 315], fill=(30, 50, 100, 255), outline=(110, 200, 255, 255), width=4)
        size = 38
        while size > 22 and rankcard._font(size).getlength(name) > 300:
            size -= 2
        text((cx, 350), name, size, (170, 180, 205) if dim else (255, 255, 255))
        if w == side:
            text((cx, 396), "WIN", 28, (255, 214, 80), glow=(255, 160, 40))
    text((W // 2, 245), f"{g['homeTeamScore']} : {g['awayTeamScore']}", 96, (255, 236, 150), glow=(255, 160, 40))
    text((W // 2, 470), summary(g), 34, (225, 236, 255))
    st = datetime.fromisoformat(g["gameDateTime"])
    text((W // 2, 540), st.strftime("%m.%d %H:%M 시작") + (f"   {g['stadium']}" if g.get("stadium") else ""), 22, (150, 165, 205))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


async def make_card(g):
    home, away = await asyncio.gather(_emblem(g.get("homeTeamEmblemUrl")), _emblem(g.get("awayTeamEmblemUrl")))
    return await asyncio.to_thread(render, g, home, away)


async def post_game(bot, chat_id, g):
    text = caption(g)
    try:
        card = await make_card(g)
        return await bot.send_photo(chat_id, card, caption=text, caption_entities=_decorate(text))
    except Exception:
        log.exception("속보 카드 실패, 글로 대체")
        return await bot.send_message(chat_id, text, entities=_decorate(text))


async def _finished():
    now = datetime.now(chatstats.KST)
    games = await predict.fetch_games((now - timedelta(days=1)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d"))
    out = [g for g in games if g.get("statusCode") == "RESULT" and not g.get("cancel") and g.get("categoryId") in fortune.POPULAR]
    rank = lambda g: predict.PRIORITY.index(g["categoryId"]) if g["categoryId"] in predict.PRIORITY else 99
    out.sort(key=lambda g: (rank(g), g["gameDateTime"]))
    return out


async def cycle(bot):
    c = cfg()
    if not (c["on"] and c["chat"]):
        return
    finished = await _finished()
    with _conn() as db:
        sent = {r[0] for r in db.execute("SELECT game_id FROM flash_sent")}
    if not c["init"]:  # 켠 직후: 이미 끝난 경기는 올리지 않고 기록만 해 둔다
        with _conn() as db:
            db.executemany("INSERT OR IGNORE INTO flash_sent VALUES (?,?,0)", [(g["gameId"], chatstats.today()) for g in finished])
        settings.set_("flash.init", "1")
        return
    with _conn() as db:
        today_n = db.execute("SELECT COUNT(*) FROM flash_sent WHERE day=? AND posted=1", (chatstats.today(),)).fetchone()[0]
    fresh = [g for g in finished if g["gameId"] not in sent][:max(0, min(MAX_PER_CYCLE, MAX_PER_DAY - today_n))]
    for g in fresh:
        try:
            await post_game(bot, c["chat"], g)
            ok = 1
        except Exception:
            log.exception("속보 올리기 실패")
            ok = 0
        with _conn() as db:
            db.execute("INSERT OR REPLACE INTO flash_sent VALUES (?,?,?)", (g["gameId"], chatstats.today(), 1 if ok else 0))
        await asyncio.sleep(1)


async def loop(bot):
    await asyncio.sleep(65)
    while True:
        try:
            await cycle(bot)
        except Exception:
            log.exception("경기 종료 속보 처리 실패")
        await asyncio.sleep(150)


def register(decorate):
    global _decorate
    _decorate = decorate
