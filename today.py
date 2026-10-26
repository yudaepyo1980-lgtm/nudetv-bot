"""이번주 빅경기 카드: 매주 월요일 아침, 앞으로 7일 안의 큰 팀끼리(또는 큰 팀이 나오는) 인기 리그 경기를 카드 한 장(과 글)으로 올린다.
기본은 꺼져 있고 /game 패널 버튼으로 켠다. 패널의 '지금 올리기'로 언제든 한 장 올릴 수 있다."""
import asyncio
import io
import logging
import random
from datetime import datetime, timedelta

from PIL import Image, ImageDraw, ImageFilter

import chatstats
import fortune
import predict
import rankcard
import settings

log = logging.getLogger("today")
_decorate = None
POST_HOUR = 10   # 월요일 이 시각 이후에 한 번
MAX_ROWS = 8
MIN_ROWS = 4
MAX_PER_LEAGUE = 3
MUST_HAVE = ["mlb", "kbo", "nba", "epl"]  # 있으면 반드시 한 경기씩 넣는 리그
# 큰 팀(네이버 일정에 나오는 이름 그대로). 두 팀 모두 크면 2점, 한 팀만 크면 1점
BIG = {
    "프리미어리그": {"맨유", "맨시티", "리버풀", "아스널", "첼시", "토트넘", "뉴캐슬"},
    "라리가": {"레알 마드리드", "바르셀로나", "AT 마드리드", "세비야"},
    "세리에 A": {"유벤투스", "인테르", "밀란", "나폴리", "로마"},
    "분데스리가": {"바이에른 뮌헨", "도르트문트", "레버쿠젠", "라이프치히"},
    "리그 1": {"PSG", "마르세유", "리옹", "모나코"},
    "K리그1": {"울산", "전북", "서울", "포항"},
    "KBO리그": {"삼성", "KIA", "LG", "두산", "SSG", "롯데", "한화"},
    "프로농구": {"서울 SK", "창원 LG", "부산 KCC", "안양 정관장", "울산 현대모비스"},
    "NBA": {"LA레이커스", "골든스테이트", "보스턴", "뉴욕", "댈러스", "덴버", "마이애미", "밀워키", "필라델피아", "피닉스"},
    "메이저리그": {"LA다저스", "뉴욕 양키스", "뉴욕 메츠", "휴스턴", "애틀랜타"},
    "남자배구": {"대한항공", "현대캐피탈"},
    "여자배구": {"흥국생명", "한국도로공사", "GS칼텍스"},
}
DAYS = "월화수목금토일"
SPORT_COLOR = {"football": (70, 140, 240), "baseball": (235, 80, 80), "basketball": (245, 150, 50), "volleyball": (60, 190, 110)}


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS today_sent (day TEXT, chat_id INTEGER, PRIMARY KEY (day, chat_id))")
    return c


def _week_key():
    """이번 주 월요일 날짜(한 주에 한 번만 올리기 위한 표시)"""
    now = datetime.now(chatstats.KST)
    return (now - timedelta(days=now.weekday())).strftime("%Y-%m-%d")


def cfg():
    chat = settings.get("today.chat")
    return {"on": settings.get("today.on") == "1", "chat": int(chat) if chat else None,
            "hour": int(settings.get("today.hour", str(POST_HOUR)))}


def big_score(g):
    teams = BIG.get(g.get("categoryName"), set())
    return int(g["homeTeamName"] in teams) + int(g["awayTeamName"] in teams)


async def pick_games():
    """앞으로 7일 안의 인기 리그 예정 경기 중 큰 경기를 고른다. (점수 높은 순, 리그 순서, 시간 순서로 최대 8개 뽑고 카드에서는 시간 순서)"""
    now = datetime.now(chatstats.KST)
    games = await predict.fetch_games(now.strftime("%Y-%m-%d"), (now + timedelta(days=6)).strftime("%Y-%m-%d"))
    games = [g for g in games if g.get("categoryId") in fortune.POPULAR and g.get("statusCode") == "BEFORE"
             and not g.get("cancel") and not g.get("timeTbd") and datetime.fromisoformat(g["gameDateTime"]) > now.replace(tzinfo=None)]
    rank = lambda g: predict.PRIORITY.index(g["categoryId"]) if g["categoryId"] in predict.PRIORITY else 99
    games.sort(key=lambda g: (-big_score(g), rank(g), g["gameDateTime"]))
    # 같은 대진(연전)은 가장 이른 한 경기만 남긴다
    pairs, uniq = set(), []
    for g in games:
        pair = (g["categoryId"], frozenset((g["homeTeamName"], g["awayTeamName"])))
        if pair not in pairs:
            pairs.add(pair)
            uniq.append(g)
    out, per = [], {}

    def take(g):
        out.append(g)
        per[g["categoryId"]] = per.get(g["categoryId"], 0) + 1

    for lg in MUST_HAVE:  # 큰 팀이 없는 주에도 이 리그들은 대표 경기를 하나씩 넣는다
        first = next((g for g in uniq if g["categoryId"] == lg), None)
        if first:
            take(first)
    for g in uniq:
        if len(out) >= MAX_ROWS:
            break
        if g in out or per.get(g["categoryId"], 0) >= MAX_PER_LEAGUE or (big_score(g) == 0 and len(out) >= MIN_ROWS):
            continue
        take(g)
    out.sort(key=lambda g: g["gameDateTime"])
    return out, len(games)


def _label(g):
    st = datetime.fromisoformat(g["gameDateTime"])
    return f"{st.strftime('%m/%d')}({DAYS[st.weekday()]}) {st.strftime('%H:%M')}"


def caption(games, total):
    now = datetime.now(chatstats.KST)
    lines = [f"🦊 이번주 빅경기 🦊", ""]
    lines += [f"🦊 {_label(g)} {g['homeTeamName']} vs {g['awayTeamName']}" for g in games]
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
    end = now + timedelta(days=6)
    text((W // 2, 112), "이번주 빅경기", 44, (255, 236, 150), glow=(255, 160, 40))
    text((W // 2, 158), f"{now.strftime('%m/%d')}({DAYS[now.weekday()]}) ~ {end.strftime('%m/%d')}({DAYS[end.weekday()]})" + (f"   그 밖에 {total - len(games)}개" if total > len(games) else ""), 24, (170, 205, 245))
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
        text((345, y + 30), _label(g), 28, (255, 236, 150))
        match = f"{g['homeTeamName']} vs {g['awayTeamName']}"
        size = 32
        while size > 18 and rankcard._font(size).getlength(match) > 420:
            size -= 2
        text((755, y + 30), match, size, (255, 255, 255))
    text((W // 2, H - 44), "큰 경기는 방에서 같이 응원해요! 스코어와 관심 팀은 메뉴에서 확인하세요.", 20, (150, 165, 205))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=92)
    return buf.getvalue()


async def post_today(bot, chat_id, force=False):
    """카드를 올린다. 올릴 경기가 없거나 오늘 이미 올렸으면 None"""
    week = _week_key()
    with _conn() as c:
        if not force and c.execute("SELECT 1 FROM today_sent WHERE day=? AND chat_id=?", (week, chat_id)).fetchone():
            return None
    games, total = await pick_games()
    if not games:
        return None
    text = caption(games, total)
    try:
        card = await asyncio.to_thread(render, games, total)
        msg = await bot.send_photo(chat_id, card, caption=text[:1020], caption_entities=_decorate(text[:1020]))
    except Exception:
        log.exception("빅경기 카드 실패, 글로 대체")
        msg = await bot.send_message(chat_id, text, entities=_decorate(text))
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO today_sent VALUES (?,?)", (week, chat_id))
    return msg


async def loop(bot):
    await asyncio.sleep(70)
    while True:
        try:
            c = cfg()
            now = datetime.now(chatstats.KST)
            if c["on"] and c["chat"] and now.weekday() == 0 and c["hour"] <= now.hour < 20:  # 월요일
                await post_today(bot, c["chat"])
        except Exception:
            log.exception("빅경기 카드 처리 실패")
        await asyncio.sleep(120)


def register(decorate):
    global _decorate
    _decorate = decorate
