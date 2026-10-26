"""오늘의 운세: 방에서 '운세'를 입력하면 하루에 한 번 스포츠 관전 운세(별점, 한 줄 풀이, 행운의 팀·숫자·색)를 카드로 보여 준다.
같은 사람은 같은 날 같은 결과가 나온다. 재미로 보는 운세이며 경기 결과를 맞히는 예측이 아니다."""
import asyncio
import hashlib
import io
import logging
import random
import time

from PIL import Image, ImageDraw, ImageFilter
from telegram import Update
from telegram.ext import ContextTypes, MessageHandler, filters

import chatstats
import rankcard

log = logging.getLogger("fortune")
_decorate = None
_display_name = None

COMMENTS = {
    5: ["오늘은 응원하는 마음이 그대로 전해지는 날! 경기 시간에 맞춰 편하게 즐겨 보세요.",
        "좋은 기운이 가득해요. 친구와 함께 관전하면 즐거움이 두 배가 돼요.",
        "보는 경기마다 흥미진진한 장면이 나올 거예요. 하이라이트를 놓치지 마세요."],
    4: ["기분 좋은 하루예요. 평소 좋아하는 팀 경기부터 챙겨 보세요.",
        "관전 분위기가 좋아요. 방에서 응원 한마디 남기면 더 즐거워져요.",
        "작은 행운이 따르는 날이에요. 간식과 함께 느긋하게 시청해 보세요."],
    3: ["무난하고 편안한 하루예요. 새로운 종목 경기를 하나 구경해 보는 건 어때요?",
        "차분하게 즐기면 좋은 날이에요. 결과보다 경기 내용을 즐겨 보세요.",
        "평범한 하루지만 의외의 명장면이 나올 수 있어요. 끝까지 지켜보세요."],
    2: ["조금 아쉬운 장면이 나올 수 있어요. 승패에 너무 마음 쓰지 말고 가볍게 즐기세요.",
        "응원이 힘든 날이에요. 경기 전 스트레칭과 물 한 잔으로 컨디션을 챙기세요.",
        "예상과 다른 흐름이 나올 수 있어요. 열린 마음으로 관전해 보세요."],
    1: ["오늘은 휴식도 응원이에요. 무리하지 말고 하이라이트만 가볍게 확인해 보세요.",
        "마음이 급해지기 쉬운 날이에요. 천천히 숨 고르며 즐겨 보세요.",
        "내일을 기약하는 날! 오늘은 푹 쉬고 다음 경기를 기다려 보세요."],
}
COLORS = [("빨강", (235, 70, 70)), ("주황", (245, 150, 50)), ("노랑", (245, 205, 60)), ("초록", (60, 190, 110)),
          ("파랑", (70, 140, 240)), ("보라", (150, 100, 220)), ("분홍", (240, 130, 180)), ("하양", (235, 240, 250))]
GENERIC_TEAMS = ["내가 응원하는 팀", "오늘 처음 보는 팀", "응원가가 신나는 팀", "유니폼이 마음에 드는 팀"]


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS fortune_log (day TEXT, chat_id INTEGER, user_id INTEGER, PRIMARY KEY (day, chat_id, user_id))")
    return c


def roll(user_id, day, teams):
    """사용자와 날짜가 같으면 항상 같은 결과가 나오게 만든다."""
    seed = int(hashlib.sha256(f"{user_id}:{day}".encode()).hexdigest()[:12], 16)
    rnd = random.Random(seed)
    stars = rnd.choices([1, 2, 3, 4, 5], weights=[1, 2, 4, 4, 2])[0]
    team = rnd.choice(teams) if teams else rnd.choice(GENERIC_TEAMS)
    return {"stars": stars, "comment": rnd.choice(COMMENTS[stars]), "team": team,
            "number": rnd.randint(1, 9), "color": rnd.choice(COLORS)}


def stars_text(n):
    return "★" * n + "☆" * (5 - n)


def _wrap(text, width):
    lines, cur = [], ""
    for word in text.split(" "):
        if len(cur) + len(word) + (1 if cur else 0) > width and cur:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    if cur:
        lines.append(cur)
    return lines


def _star(d, cx, cy, r, fill, outline):
    import math
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rad = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
    d.polygon(pts, fill=fill, outline=outline)


def render(name, res, date_text):
    W, H = 1024, 576
    rnd = random.Random(9)
    img = Image.new("RGBA", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(14 + 16 * t), int(12 + 18 * t), int(48 + 40 * t), 255))
    bk = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bk)
    for _ in range(50):
        x, y, r = rnd.randint(0, W), rnd.randint(0, H), rnd.randint(3, 16)
        bd.ellipse([x - r, y - r, x + r, y + r], fill=rnd.choice([(255, 225, 140), (190, 160, 255), (140, 210, 255)]) + (rnd.randint(40, 120),))
    img.alpha_composite(bk.filter(ImageFilter.GaussianBlur(3)))

    def text(xy, t, size, fill, anchor="mm", glow=None):
        f = rankcard._font(size)
        if glow:
            lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            ImageDraw.Draw(lay).text(xy, t, font=f, fill=glow + (255,), anchor=anchor)
            img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(8)))
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).text(xy, t, font=f, fill=255, anchor=anchor)
        ob = Image.new("RGBA", (W, H), (6, 8, 30, 0))
        ob.putalpha(m.filter(ImageFilter.MaxFilter(7)))
        img.alpha_composite(ob)
        ImageDraw.Draw(img).text(xy, t, font=f, fill=fill, anchor=anchor)

    isz = 50
    tw = rankcard._font(48).getlength("누드") + rankcard._font(48).getlength("TV")
    x0 = (W - (isz + 12 + tw)) / 2
    img.alpha_composite(rankcard._tv_icon(isz), (int(x0), 18))
    text((x0 + isz + 12, 44), "누드", 48, (255, 255, 255), "lm")
    text((x0 + isz + 12 + rankcard._font(48).getlength("누드"), 44), "TV", 48, rankcard.GREEN, "lm", glow=rankcard.GREEN)
    text((W // 2, 100), f"오늘의 운세  {date_text}", 34, (255, 236, 150), "mm", glow=(255, 160, 40))
    text((W // 2, 150), f"{rankcard.clean(name, 14)}님", 38, (255, 255, 255))
    for i in range(5):  # 별점
        _star(ImageDraw.Draw(img), W // 2 - 160 + i * 80, 212, 30,
              (255, 214, 80, 255) if i < res["stars"] else (70, 76, 110, 255), (150, 100, 10, 255) if i < res["stars"] else (110, 118, 150, 255))
    for i, line in enumerate(_wrap(res["comment"], 22)[:3]):
        text((W // 2, 286 + i * 42), line, 30, (225, 236, 255))
    # 아래 3칸
    items = [("행운의 팀", res["team"]), ("행운의 숫자", str(res["number"])), ("행운의 색", res["color"][0])]
    x0, bw, gap, y0, bh = 62, 288, 22, 400, 130
    for i, (label, val) in enumerate(items):
        x = x0 + i * (bw + gap)
        pill = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(pill).rounded_rectangle([x, y0, x + bw, y0 + bh], radius=26, fill=(14, 36, 80, 220), outline=(110, 200, 255, 255), width=3)
        img.alpha_composite(pill)
        text((x + bw // 2, y0 + 30), label, 24, (170, 205, 245))
        size = 36
        while size > 20 and rankcard._font(size).getlength(val) > bw - 30:
            size -= 2
        if i == 2:
            ImageDraw.Draw(img).ellipse([x + bw // 2 - 78, y0 + 64, x + bw // 2 - 46, y0 + 96], fill=res["color"][1] + (255,), outline=(255, 255, 255, 255), width=2)
            text((x + bw // 2 + 8, y0 + 88), val, size, (255, 255, 255))
        else:
            text((x + bw // 2, y0 + 88), val, size, (255, 236, 150))
    text((W // 2, 556), "재미로 보는 운세예요. 경기 결과를 맞히는 예측이 아니에요.", 20, (150, 165, 205))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


POPULAR = ["kbo", "epl", "kleague", "mlb", "nba", "primera", "bundesliga", "seria", "ligue1", "kbl", "kovo", "wkovo"]  # 행운의 팀을 뽑을 인기 리그


async def _today_teams():
    """오늘 인기 리그 경기의 팀 이름. 경기 상태와 상관없이 모아서, 하루 동안 목록이 바뀌지 않게 한다."""
    try:
        import predict
        games = await predict.fetch_games(chatstats.today(), chatstats.today())
        return sorted({g[k] for g in games if g.get("categoryId") in POPULAR for k in ("homeTeamName", "awayTeamName")})
    except Exception:
        return []


def caption(name, res):
    return (f"🦊 {name}님의 오늘의 운세 🦊\n\n🦊 {stars_text(res['stars'])}\n🦊 {res['comment']}\n\n"
            f"🦊 행운의 팀 {res['team']} · 숫자 {res['number']} · 색 {res['color'][0]}")


async def fortune(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u, chat = update.effective_user, update.effective_chat
    if not u or u.is_bot:
        return
    day = chatstats.today()
    name = _display_name(u)
    with _conn() as c:
        seen = c.execute("SELECT 1 FROM fortune_log WHERE day=? AND chat_id=? AND user_id=?", (day, chat.id, u.id)).fetchone()
        c.execute("INSERT OR IGNORE INTO fortune_log VALUES (?,?,?)", (day, chat.id, u.id))
    teams = await _today_teams()
    res = roll(u.id, day, teams)
    if seen:  # 같은 날 두 번째부터는 짧게
        text = f"🦊 {name}님의 운세는 하루에 한 번만 카드로 보여 드려요.\n🦊 {stars_text(res['stars'])} · 행운의 팀 {res['team']}"
        await update.message.reply_text(text, entities=_decorate(text))
        return
    text = caption(name, res)
    try:
        card = await asyncio.to_thread(render, name, res, time.strftime("%m/%d"))
        await update.message.reply_photo(card, caption=text, caption_entities=_decorate(text))
    except Exception:
        log.exception("운세 카드 실패, 글로 대체")
        await update.message.reply_text(text, entities=_decorate(text))


def register(app, decorate, display_name):
    global _decorate, _display_name
    _decorate, _display_name = decorate, display_name
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(운세|오늘의운세|오늘의 운세)\s*$"), fortune))
