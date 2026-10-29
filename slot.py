"""오락 슬롯머신: 그룹방에서 '슬롯'을 입력하면 직접 그린 슬롯머신이 돌아가는 애니메이션(GIF)이 올라온다.
점수는 '오락실 점수'로만 쌓이고(잃지 않음, 하루 LIMIT번), 출석 포인트나 다른 보상과 연결되어 있지 않다."""
import asyncio
import io
import logging
import os
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from telegram import Update
from telegram.ext import ContextTypes, MessageHandler, filters

import chatstats

log = logging.getLogger(__name__)

LIMIT = 10  # 하루 돌릴 수 있는 횟수
HERE = os.path.dirname(os.path.abspath(__file__))
JUA = os.path.join(HERE, "fonts", "Jua-Regular.ttf")
WEIGHTS = {"seven": 6, "bell": 10, "star": 14, "grape": 20, "lemon": 25, "cherry": 25}
W, H = 480, 400
CELL_W, CELL_H = 120, 150
REELS_X = (40, 180, 320)
REELS_Y = 100
STOPS = (18, 28, 38)   # 각 릴이 멈추는 프레임
FRAMES = 44
FRAME_MS = 60

_decorate = None
_display_name = None
_busy = set()


def _font(size):
    try:
        return ImageFont.truetype(JUA, size)
    except Exception:
        return ImageFont.load_default()


def payout(s):
    """(점수, 이름) — 꽝이어도 참가 점수 1점이라 잃지 않는다"""
    if s[0] == s[1] == s[2]:
        return (100, "JACKPOT 777!") if s[0] == "seven" else (30, "트리플!")
    if s.count("seven") == 2:
        return 10, "세븐 두 개!"
    if len(set(s)) == 2:
        return 5, "두 개 맞음"
    if "cherry" in s:
        return 2, "체리 보너스"
    return 1, "참가 점수"


def _cell(name):
    """릴 한 칸(120x150) 그림"""
    im = Image.new("RGBA", (CELL_W, CELL_H), (255, 247, 224, 255))
    d = ImageDraw.Draw(im)
    cx, cy = CELL_W // 2, CELL_H // 2
    if name == "cherry":
        d.line([(cx - 16, cy + 8), (cx + 4, cy - 38)], fill=(70, 110, 40), width=4)
        d.line([(cx + 20, cy + 14), (cx + 4, cy - 38)], fill=(70, 110, 40), width=4)
        d.ellipse([cx - 40, cy + 2, cx - 4, cy + 38], fill=(214, 30, 50), outline=(130, 10, 25), width=3)
        d.ellipse([cx + 2, cy + 8, cx + 38, cy + 44], fill=(228, 40, 60), outline=(130, 10, 25), width=3)
        d.ellipse([cx - 34, cy + 8, cx - 24, cy + 18], fill=(255, 190, 190))
        d.ellipse([cx + 8, cy + 14, cx + 18, cy + 24], fill=(255, 190, 190))
        d.ellipse([cx + 4, cy - 46, cx + 36, cy - 28], fill=(80, 160, 60), outline=(40, 100, 30), width=2)
    elif name == "lemon":
        d.ellipse([cx - 44, cy - 30, cx + 44, cy + 30], fill=(255, 226, 52), outline=(190, 150, 0), width=4)
        d.polygon([(cx - 50, cy), (cx - 38, cy - 8), (cx - 38, cy + 8)], fill=(255, 226, 52), outline=(190, 150, 0))
        d.polygon([(cx + 50, cy), (cx + 38, cy - 8), (cx + 38, cy + 8)], fill=(255, 226, 52), outline=(190, 150, 0))
        d.ellipse([cx - 28, cy - 20, cx - 8, cy - 8], fill=(255, 250, 180))
    elif name == "grape":
        pts = [(0, -34), (-18, -12), (18, -12), (-34, 12), (0, 12), (34, 12), (-17, 36), (17, 36)]
        for dx, dy in pts:
            d.ellipse([cx + dx - 17, cy + dy - 17 + 4, cx + dx + 17, cy + dy + 17 + 4], fill=(140, 70, 200), outline=(80, 30, 130), width=2)
            d.ellipse([cx + dx - 10, cy + dy - 11 + 4, cx + dx - 2, cy + dy - 3 + 4], fill=(205, 170, 245))
        d.line([(cx, cy - 36), (cx + 6, cy - 54)], fill=(90, 120, 40), width=5)
    elif name == "bell":
        d.polygon([(cx, cy - 42), (cx + 28, cy - 22), (cx + 36, cy + 22), (cx + 46, cy + 34), (cx - 46, cy + 34), (cx - 36, cy + 22), (cx - 28, cy - 22)],
                  fill=(255, 200, 40), outline=(170, 110, 0))
        d.ellipse([cx - 8, cy - 54, cx + 8, cy - 38], fill=(255, 200, 40), outline=(170, 110, 0), width=3)
        d.ellipse([cx - 10, cy + 34, cx + 10, cy + 54], fill=(200, 130, 10), outline=(130, 80, 0), width=2)
        d.ellipse([cx - 18, cy - 20, cx - 8, cy], fill=(255, 238, 160))
    elif name == "star":
        import math
        pts = []
        for i in range(10):
            r = 48 if i % 2 == 0 else 21
            a = -math.pi / 2 + i * math.pi / 5
            pts.append((cx + r * math.cos(a), cy + 4 + r * math.sin(a)))
        d.polygon(pts, fill=(255, 205, 40), outline=(190, 120, 0))
        d.ellipse([cx - 8, cy - 12, cx + 8, cy + 4], fill=(255, 240, 170))
    else:  # seven
        f = _font(130)
        d.text((cx, cy + 4), "7", font=f, fill=(222, 30, 40), anchor="mm", stroke_width=6, stroke_fill=(110, 10, 20))
    return im


_cells = {}


def _cell_img(name):
    if name not in _cells:
        _cells[name] = _cell(name)
    return _cells[name]


def _glow(im, fn, radius=6):
    """fn(draw)로 그린 모양을 번지게 해서 빛나는 효과를 더한다"""
    layer = Image.new("RGB", im.size, (0, 0, 0))
    fn(ImageDraw.Draw(layer))
    blur = layer.filter(ImageFilter.GaussianBlur(radius))
    return ImageChops.add(im, blur)


_bases = {}
_shade = []


def _shade_overlay():
    """릴 창에 둥근 느낌을 주는 위아래 그늘과 반사광"""
    if not _shade:
        ov = Image.new("RGBA", (CELL_W, CELL_H), (0, 0, 0, 0))
        px = ov.load()
        for y in range(CELL_H):
            t = abs(y - CELL_H / 2) / (CELL_H / 2)
            a = int(150 * max(0.0, t - 0.35) / 0.65)
            for x in range(CELL_W):
                px[x, y] = (0, 0, 0, a)
        d = ImageDraw.Draw(ov)
        d.polygon([(8, 4), (46, 4), (22, CELL_H - 4), (4, CELL_H - 4)], fill=(255, 255, 255, 28))
        _shade.append(ov)
    return _shade[0]


def _base(phase=0, flash=False):
    key = (phase, flash)
    if key in _bases:
        return _bases[key].copy()
    im = Image.new("RGB", (W, H), (14, 8, 28))
    d = ImageDraw.Draw(im)
    # 본체와 옆 네온 띠
    d.rounded_rectangle([6, 6, W - 6, H - 6], 26, fill=(34, 14, 64), outline=(120, 70, 200), width=4)
    for x0 in (14, W - 26):
        for y in range(96, 262, 6):
            c = [(255, 60, 140), (80, 200, 255), (255, 220, 60)][(y // 6 + phase) % 3]
            d.rectangle([x0, y, x0 + 10, y + 3], fill=c)
    # 위쪽 간판: 붉은색에서 노란색으로 이어지는 띠와 글자
    for y in range(16, 82):
        t = (y - 16) / 66
        d.line([(22, y), (W - 22, y)], fill=(int(220 + 35 * t), int(30 + 170 * t), 20))
    d.rounded_rectangle([22, 16, W - 22, 82], 14, outline=(255, 240, 160), width=3)
    for i in range(34, W - 34, 28):  # 간판 번쩍이 줄
        c = (255, 255, 255) if (i // 28 + phase) % 2 == 0 else (255, 120, 40)
        d.polygon([(i, 20), (i + 10, 20), (i + 4, 30)], fill=c)
    f = _font(40)
    title = "누드TV 슬롯"
    im = _glow(im, lambda g: g.text((W // 2, 52), title, font=f, fill=(255, 210, 60), anchor="mm"), 7)
    d = ImageDraw.Draw(im)
    d.text((W // 2, 52), title, font=f, fill=(255, 250, 200), anchor="mm", stroke_width=3, stroke_fill=(150, 30, 20))
    # 릴 창 (크롬 테두리)
    d.rounded_rectangle([REELS_X[0] - 16, REELS_Y - 14, REELS_X[2] + CELL_W + 16, REELS_Y + CELL_H + 14], 16, fill=(200, 205, 220), outline=(255, 255, 255), width=2)
    for x in REELS_X:
        d.rectangle([x - 4, REELS_Y - 4, x + CELL_W + 4, REELS_Y + CELL_H + 4], fill=(20, 20, 30))
    # 둘레 전구 (번갈아 깜빡임, 당첨 때는 전부 금색)
    pts = [(x, 10) for x in range(18, W - 10, 22)] + [(x, H - 10) for x in range(18, W - 10, 22)]
    pts += [(10, y) for y in range(30, H - 20, 22)] + [(W - 10, y) for y in range(30, H - 20, 22)]
    bulbs = []
    for i, (x, y) in enumerate(pts):
        on = flash or (i + phase) % 2 == 0
        bulbs.append((x, y, on))
    im = _glow(im, lambda g: [g.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(255, 200, 50)) for x, y, on in bulbs if on], 5)
    d = ImageDraw.Draw(im)
    for x, y, on in bulbs:
        d.ellipse([x - 4, y - 4, x + 4, y + 4], fill=(255, 245, 170) if on else (90, 70, 40))
    # 아래: 표시창과 버튼 세 개
    d.rounded_rectangle([60, 270, W - 60, 322], 10, fill=(8, 6, 14), outline=(150, 150, 170), width=2)
    for k, x in enumerate((110, 240, 370)):
        col = [(235, 50, 60), (250, 205, 40), (60, 140, 250)][k]
        d.ellipse([x - 24, 342, x + 24, 390], fill=(30, 30, 40))
        d.ellipse([x - 20, 346, x + 20, 386], fill=col, outline=(255, 255, 255), width=2)
        d.ellipse([x - 12, 352, x - 2, 362], fill=(255, 255, 255))
    _bases[key] = im
    return im.copy()


def render(symbols, text, sub, score=0):
    """symbols: 최종 심볼 3개. 돌다가 차례로 멈추는 GIF 바이트"""
    names = list(WEIGHTS)
    strips = []
    for i in range(3):
        n = STOPS[i] // 2 + 6
        cells = [random.choice(names) for _ in range(n)] + [symbols[i]]
        strip = Image.new("RGBA", (CELL_W, CELL_H * len(cells)))
        for k, c in enumerate(cells):
            strip.paste(_cell_img(c), (0, k * CELL_H))
        strips.append((strip, len(cells) - 1))
    frames = []
    shade = _shade_overlay()
    for f in range(FRAMES):
        big = f >= STOPS[2] + 1 and score >= 30
        im = _base((f // 2) % 2, big)
        for i in range(3):
            strip, last = strips[i]
            p = min(f / STOPS[i], 1.0)
            e = 1 - (1 - p) ** 3 if p < 1 else 1.0
            off = int(round(last * CELL_H * e))
            win = strip.crop((0, off, CELL_W, off + CELL_H))
            win.alpha_composite(shade)
            im.paste(win.convert("RGB"), (REELS_X[i], REELS_Y))
        d = ImageDraw.Draw(im)
        if f >= STOPS[2] + 1:
            d.line([(REELS_X[0] - 14, REELS_Y + CELL_H // 2), (REELS_X[2] + CELL_W + 14, REELS_Y + CELL_H // 2)], fill=(255, 70, 70), width=3)
            d.text((W // 2, 292), text, font=_font(30), fill=(255, 170, 40), anchor="mm")
            d.text((W // 2, 314), sub, font=_font(14), fill=(255, 220, 150), anchor="mm")
        frames.append(im.quantize(colors=96, dither=Image.NONE))
    durations = [FRAME_MS] * (FRAMES - 1) + [4000]
    buf = io.BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:], duration=durations, loop=1, optimize=False)
    buf.seek(0)
    buf.name = "slot.gif"
    return buf


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS slot_day (day TEXT, chat_id INTEGER, user_id INTEGER, name TEXT, spins INTEGER, "
              "points INTEGER, PRIMARY KEY (day, chat_id, user_id))")
    c.execute("CREATE TABLE IF NOT EXISTS slot_total (chat_id INTEGER, user_id INTEGER, name TEXT, total INTEGER, "
              "jackpots INTEGER, PRIMARY KEY (chat_id, user_id))")
    return c


def _spins_today(chat_id, user_id):
    with _conn() as c:
        row = c.execute("SELECT spins FROM slot_day WHERE day=? AND chat_id=? AND user_id=?", (chat_id and chatstats.today(), chat_id, user_id)).fetchone()
    return row[0] if row else 0


def _record(chat_id, user_id, name, pts, jackpot):
    day = chatstats.today()
    with _conn() as c:
        c.execute("INSERT INTO slot_day VALUES (?,?,?,?,1,?) ON CONFLICT(day, chat_id, user_id) DO UPDATE SET "
                  "name=excluded.name, spins=spins+1, points=points+?", (day, chat_id, user_id, name, pts, pts))
        c.execute("INSERT INTO slot_total VALUES (?,?,?,?,?) ON CONFLICT(chat_id, user_id) DO UPDATE SET "
                  "name=excluded.name, total=total+?, jackpots=jackpots+?", (chat_id, user_id, name, pts, int(jackpot), pts, int(jackpot)))
        today = c.execute("SELECT spins, points FROM slot_day WHERE day=? AND chat_id=? AND user_id=?", (day, chat_id, user_id)).fetchone()
        total = c.execute("SELECT total FROM slot_total WHERE chat_id=? AND user_id=?", (chat_id, user_id)).fetchone()[0]
    return today[0], today[1], total


async def spin(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    u, chat = update.effective_user, update.effective_chat
    if not u or u.is_bot or not update.message:
        return
    key = (chat.id, u.id)
    if key in _busy:
        return
    if _spins_today(chat.id, u.id) >= LIMIT:
        text = f"🦊 오늘 슬롯 {LIMIT}번을 모두 돌렸어요. 내일 또 도전해 보세요!"
        await update.message.reply_text(text, entities=_decorate(text))
        return
    _busy.add(key)
    try:
        symbols = random.choices(list(WEIGHTS), weights=list(WEIGHTS.values()), k=3)
        pts, label = payout(symbols)
        name = _display_name(u)
        gif = await asyncio.to_thread(render, symbols, label, f"+{pts}점", pts)
        spins, today_pts, total = _record(chat.id, u.id, name, pts, pts == 100)
        text = (f"🦊 {name}님의 슬롯 🦊\n🦊 {label} +{pts}점\n"
                f"🦊 오늘 {spins}/{LIMIT}번 · 오늘 {today_pts}점 · 누적 {total}점")
        await update.message.reply_animation(gif, caption=text, caption_entities=_decorate(text))
    except Exception:
        log.exception("슬롯 처리 실패")
    finally:
        _busy.discard(key)


async def ranking(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    with _conn() as c:
        today = c.execute("SELECT name, points, spins FROM slot_day WHERE day=? AND chat_id=? ORDER BY points DESC, spins ASC LIMIT 5",
                          (chatstats.today(), chat.id)).fetchall()
        total = c.execute("SELECT name, total, jackpots FROM slot_total WHERE chat_id=? ORDER BY total DESC LIMIT 5", (chat.id,)).fetchall()
    if not today and not total:
        text = "🦊 아직 슬롯 기록이 없어요. '슬롯'을 입력해 첫 판을 돌려 보세요!"
    else:
        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = ["🦊 오늘의 슬롯 TOP 5 🦊", ""]
        lines += [f"{medals.get(i, str(i) + '.')} {n} · {p}점 ({s}번)" for i, (n, p, s) in enumerate(today, 1)] or ["아직 없어요"]
        lines += ["", "🦊 누적 TOP 5"]
        lines += [f"{medals.get(i, str(i) + '.')} {n} · {t}점" + (f" · 잭팟 {j}번" if j else "") for i, (n, t, j) in enumerate(total, 1)]
        text = "\n".join(lines)
    await update.message.reply_text(text, entities=_decorate(text))


def register(app, decorate, display_name):
    global _decorate, _display_name
    _decorate, _display_name = decorate, display_name
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(슬롯|슬롯머신)\s*$"), spin))
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.Regex(r"^\s*[.。/]?\s*(슬롯순위|슬롯 순위)\s*$"), ranking))
