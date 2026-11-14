"""채팅 순위 카드: 오늘 1~3위를 시상대 모양 이미지로 그려 준다."""
import io
import os
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
JUA = os.path.join(HERE, "fonts", "Jua-Regular.ttf")
ICON = os.path.join(HERE, "assets", "tv_icon.png")
W, H, K = 1024, 576, 1  # K: 확대해서 그린 뒤 줄이는 배율(1이면 빠르고, 2면 선이 더 매끈하지만 느림)
MEDALS = {1: ((255, 236, 150), (233, 170, 40), (150, 95, 10)),
          2: ((240, 244, 250), (178, 190, 205), (96, 108, 126)),
          3: ((250, 205, 160), (205, 125, 60), (120, 64, 24))}
BRAND = (235, 60, 70)  # 황소TV 빨강
GREEN, WHITE = BRAND, (255, 255, 255)  # GREEN 은 예전 이름(다른 파일에서도 씀)


def _font(size):
    return ImageFont.truetype(JUA, size * K)


_missing = [None]


def _glyph(f, c):
    """글자 모양을 바이트로 (없는 글자는 빈 칸 모양과 같아짐)"""
    im = Image.new("L", (90, 90), 0)
    ImageDraw.Draw(im).text((10, 10), c, font=f, fill=255)
    return im.tobytes()


def clean(name, limit=9):
    """주아체에 없는 글자(이모지 등)는 빼고, 길면 줄인다."""
    f = ImageFont.truetype(JUA, 40)
    if _missing[0] is None:
        _missing[0] = _glyph(f, "\U0010FFFF")
    out = "".join(c for c in str(name) if c == " " or (_glyph(f, c) != _missing[0] and any(_glyph(f, c))))
    out = out.strip() or "회원"
    return out if len(out) <= limit else out[:limit - 1] + "…"


def _tv_icon(size):
    """황소TV 아이콘: 어두운 빨강 둥근 네모 안에 황소 얼굴 (assets/bull_icon.png 가 없으면 기본 도형)"""
    bull = os.path.join(HERE, "assets", "bull_icon.png")
    if os.path.exists(bull):
        S = size * 4
        ic = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        g = Image.new("RGBA", (S, S))
        gd = ImageDraw.Draw(g)
        for y in range(S):
            t = y / S
            gd.line([(0, y), (S, y)], fill=(int(120 - 50 * t), int(18 - 8 * t), int(26 - 10 * t), 255))
        m = Image.new("L", (S, S), 0)
        ImageDraw.Draw(m).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.24), fill=255)
        ic.paste(g, mask=m)
        face = Image.open(bull).convert("RGBA")
        face.thumbnail((int(S * 0.88), int(S * 0.88)), Image.LANCZOS)
        ic.alpha_composite(face, ((S - face.width) // 2, (S - face.height) // 2 + int(S * 0.02)))
        return ic.resize((size, size), Image.LANCZOS)
    S = size * 4
    ic = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    g = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(g)
    for y in range(S):
        t = y / S
        gd.line([(0, y), (S, y)], fill=(int(52 - 20 * t), int(214 - 30 * t), int(112 - 25 * t), 255))
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.24), fill=255)
    ic.paste(g, mask=m)
    d = ImageDraw.Draw(ic)
    w = int(S * 0.07)
    d.rounded_rectangle([S * 0.22, S * 0.36, S * 0.78, S * 0.76], radius=int(S * 0.08), outline="white", width=w)
    d.line([(S * 0.5, S * 0.36), (S * 0.38, S * 0.22)], fill="white", width=w)
    d.line([(S * 0.5, S * 0.36), (S * 0.62, S * 0.22)], fill="white", width=w)
    for px, py in [(0.38, 0.22), (0.62, 0.22)]:
        d.ellipse([S * px - w / 2, S * py - w / 2, S * px + w / 2, S * py + w / 2], fill="white")
    d.ellipse([S * 0.47, S * 0.52, S * 0.53, S * 0.58], fill="white")
    return ic.resize((size, size), Image.LANCZOS)


def _grad(w, h, c1, c2):
    g = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(g)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)) + (255,))
    return g


_cache = {}


def cached_key(top, date_text):
    return (date_text, tuple((n, c) for _, n, c in top[:3]))


def render(top, date_text, title="TODAY 채팅 순위", fmt=lambda n: f"{n}회"):
    """top: [(user_id, name, count), ...] 앞의 3명을 그린다. JPEG 바이트를 돌려준다."""
    random.seed(5)
    w, h = W * K, H * K
    img = Image.new("RGBA", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=(int(26 + 26 * t), int(8 + 8 * t), int(12 + 12 * t), 255))
    rays = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rays)
    for cx in (w * 0.2, w * 0.5, w * 0.8):
        rd.polygon([(cx - 30, 0), (cx + 30, 0), (cx + 340, h), (cx - 340, h)], fill=(255, 215, 120, 24))
    img.alpha_composite(rays.filter(ImageFilter.GaussianBlur(40)))
    bk = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bk)
    for _ in range(40):
        x, y, r = random.randint(0, w), random.randint(0, int(h * 0.7)), random.randint(8, 30)
        bd.ellipse([x - r, y - r, x + r, y + r], fill=random.choice([(255, 220, 130), (120, 200, 255), (90, 230, 160)]) + (random.randint(30, 80),))
    img.alpha_composite(bk.filter(ImageFilter.GaussianBlur(6)))

    def text(xy, t, size, fill, anchor="mm", glow=None, outline=True):
        f = _font(size)
        if glow:
            lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(lay).text(xy, t, font=f, fill=glow + (255,), anchor=anchor)
            img.alpha_composite(lay.filter(ImageFilter.GaussianBlur(10)))
        if outline:
            m = Image.new("L", (w, h), 0)
            ImageDraw.Draw(m).text(xy, t, font=f, fill=255, anchor=anchor)
            ob = Image.new("RGBA", (w, h), (4, 10, 24, 0))
            ob.putalpha(m.filter(ImageFilter.MaxFilter(9)))
            img.alpha_composite(ob)
        ImageDraw.Draw(img).text(xy, t, font=f, fill=fill, anchor=anchor)

    # 윗줄: 아이콘 + 황소TV / 둘째 줄: 제목과 날짜
    isz = 56 * K
    tw = _font(54).getlength("황소") + _font(54).getlength("TV")
    x0 = (w - (isz + 14 * K + tw)) / 2
    img.alpha_composite(_tv_icon(isz), (int(x0), 20 * K))
    text((x0 + isz + 14 * K, 48 * K), "황소", 54, WHITE, "lm")
    text((x0 + isz + 14 * K + _font(54).getlength("황소"), 48 * K), "TV", 54, GREEN, "lm", glow=GREEN)
    text((w / 2, 100 * K), f"{title}  {date_text}", 34, (255, 236, 150), "mm", glow=(255, 160, 40))

    # 시상대
    slots = {2: (w * 0.2, 372), 1: (w * 0.5, 332), 3: (w * 0.8, 412)}  # 순위 -> (가운데 x, 받침대 위 y)
    for rank, (cx, top_y) in slots.items():
        c1, c2, edge = MEDALS[rank]
        bw = 260 * K
        py = top_y * K
        pedestal = _grad(bw, h - py, tuple(int(v * 0.8) for v in c2), tuple(int(v * 0.35) for v in c2))
        pm = Image.new("L", pedestal.size, 0)
        ImageDraw.Draw(pm).rounded_rectangle([0, 0, bw - 1, pedestal.height + 40 * K], radius=22 * K, fill=255)
        img.paste(pedestal, (int(cx - bw / 2), py), pm)
        ImageDraw.Draw(img).rounded_rectangle([int(cx - bw / 2), py, int(cx + bw / 2), py + pedestal.height + 40 * K], radius=22 * K, outline=c1 + (255,), width=3 * K)
        # 메달
        mr = (58 if rank == 1 else 50) * K
        my = py - mr - 24 * K
        glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([cx - mr - 12, my - mr - 12, cx + mr + 12, my + mr + 12], fill=c1 + (170,))
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(18)))
        md = ImageDraw.Draw(img)
        md.ellipse([cx - mr, my - mr, cx + mr, my + mr], fill=edge + (255,))
        md.ellipse([cx - mr + 6 * K, my - mr + 6 * K, cx + mr - 6 * K, my + mr - 6 * K], fill=c2 + (255,))
        md.ellipse([cx - mr + 14 * K, my - mr + 14 * K, cx + mr - 14 * K, my + mr - 14 * K], fill=c1 + (255,))
        text((cx, my + 2 * K), str(rank), 64 if rank == 1 else 54, edge, outline=False)
        if rank == 1:  # 왕관
            cy0 = my - mr - 8 * K
            pts = [(cx - 44 * K, cy0), (cx - 44 * K, cy0 - 38 * K), (cx - 22 * K, cy0 - 18 * K), (cx, cy0 - 50 * K),
                   (cx + 22 * K, cy0 - 18 * K), (cx + 44 * K, cy0 - 38 * K), (cx + 44 * K, cy0)]
            md.polygon(pts, fill=(255, 214, 80, 255), outline=(150, 95, 10, 255))
        # 이름과 횟수
        if rank <= len(top):
            _, name, cnt = top[rank - 1]
            nm = clean(name)
            size = 40
            while size > 22 and _font(size).getlength(nm) > bw - 30 * K:
                size -= 2
            text((cx, py + 56 * K), nm, size, WHITE)
            text((cx, py + 104 * K), fmt(cnt), 36, (255, 236, 150), glow=(255, 160, 40))
        else:
            text((cx, py + 70 * K), "-", 44, (180, 190, 210))
    out = img.convert("RGB").resize((W, H), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=92)
    return buf.getvalue()


if __name__ == "__main__":
    import sys
    data = render([(1, "홍길동", 128), (2, "matthew", 97), (3, "황소TV😀짱", 64)], "10/26")
    open(sys.argv[1] if len(sys.argv) > 1 else "rank_preview.jpg", "wb").write(data)
