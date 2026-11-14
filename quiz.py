"""오늘의 퀴즈: 하루 한 번 스포츠 상식 퀴즈를 올리고, 저녁에 정답과 빠른 정답자(시상대 카드)를 발표한다.
정답자는 방 안의 명예 포인트를 받는다(현금성 보상 아님). 관리자는 방에서 /quiz on|off|now|reveal|status|hour N|reveal N."""
import asyncio
import logging
import random
import time
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes

import attend
import chatstats
import rankcard
import settings

log = logging.getLogger("quiz")
POINTS = 20          # 정답자 보너스 명예 포인트
POST_HOUR, REVEAL_HOUR = 12, 21
CIRCLED = "①②③④"

# (문제, [보기 4개], 정답 번호 0~3)
QUESTIONS = [
    ("2002 한일 월드컵에서 한국 대표팀의 최종 순위는?", ["8강", "4위", "3위", "준우승"], 1),
    ("축구에서 한 팀이 경기장 안에서 뛰는 선수는 골키퍼를 포함해 몇 명일까요?", ["9명", "10명", "11명", "12명"], 2),
    ("야구에서 한 이닝의 공격이 끝나려면 아웃카운트가 몇 개 필요할까요?", ["2개", "3개", "4개", "5개"], 1),
    ("농구에서 3점 라인 밖에서 던진 슛이 들어가면 몇 점일까요?", ["2점", "3점", "4점", "1점"], 1),
    ("올림픽 마라톤의 공식 거리는?", ["40km", "41.195km", "42.195km", "43.195km"], 2),
    ("2022 카타르 월드컵 우승국은?", ["프랑스", "브라질", "크로아티아", "아르헨티나"], 3),
    ("NBA 전설 마이클 조던이 시카고 불스에서 달았던 등번호는?", ["13번", "23번", "33번", "45번"], 1),
    ("배구에서 1~4세트의 기본 승리 점수는?", ["15점", "21점", "25점", "30점"], 2),
    ("테니스 4대 메이저 대회가 아닌 것은?", ["윔블던", "US오픈", "프랑스 오픈", "데이비스컵"], 3),
    ("손흥민이 프리미어리그 득점왕(공동)을 차지한 시즌은?", ["2019-20", "2020-21", "2021-22", "2022-23"], 2),
    ("박지성이 오랫동안 활약한 잉글랜드 구단은?", ["첼시", "맨체스터 유나이티드", "아스널", "리버풀"], 1),
    ("2018 러시아 월드컵 우승국은?", ["크로아티아", "벨기에", "독일", "프랑스"], 3),
    ("아이스하키에서 한 팀이 링크 위에서 뛰는 선수는 골리를 포함해 몇 명일까요?", ["5명", "6명", "7명", "8명"], 1),
    ("야구에서 한 타자가 한 경기에 안타·2루타·3루타·홈런을 모두 치는 기록은?", ["퍼펙트게임", "노히트노런", "사이클링 히트", "트리플플레이"], 2),
    ("농구에서 한 팀이 코트 위에서 뛰는 선수는 몇 명일까요?", ["4명", "5명", "6명", "7명"], 1),
    ("골프에서 규정 타수보다 1타 적게 홀을 마치는 것을 무엇이라 할까요?", ["파", "보기", "버디", "이글"], 2),
    ("배구에서 한 팀이 코트 위에서 뛰는 선수는 몇 명일까요?", ["5명", "6명", "7명", "9명"], 1),
    ("올림픽을 상징하는 오륜기의 고리는 몇 개일까요?", ["4개", "5개", "6개", "7개"], 1),
    ("축구에서 레드카드를 받으면 어떻게 될까요?", ["경고", "프리킥", "퇴장", "교체"], 2),
    ("육상 남자 100m 세계기록(9.58초)을 가진 선수는?", ["타이슨 게이", "저스틴 게이틀린", "아사파 파월", "우사인 볼트"], 3),
    ("NBA 파이널 우승팀에게 주는 트로피 이름은?", ["래리 오브라이언 트로피", "스탠리컵", "빈스 롬바르디 트로피", "클레이튼 트로피"], 0),
    ("투수가 한 경기에서 안타·볼넷·실책 없이 상대 타자를 모두 아웃시키는 기록은?", ["노히트노런", "퍼펙트게임", "세이브", "완봉"], 1),
    ("월드컵 최다 우승국(5회, 2022년 대회 기준)은?", ["독일", "이탈리아", "브라질", "아르헨티나"], 2),
    ("김연아가 2010 밴쿠버 동계올림픽 피겨스케이팅에서 딴 메달 색은?", ["금", "은", "동", "메달 없음"], 0),
    ("테니스에서 0점을 부르는 말은?", ["러브", "듀스", "어드밴티지", "폴트"], 0),
    ("배드민턴에서 치는 공을 무엇이라 부를까요?", ["볼", "셔틀콕", "퍽", "디스크"], 1),
    ("KBO 프로야구 구단 중 '베어스'라는 이름을 쓰는 팀은?", ["LG 트윈스", "롯데 자이언츠", "두산 베어스", "한화 이글스"], 2),
    ("KBO 프로야구 정규시즌에서 한 팀이 치르는 경기 수(2015년 이후)는?", ["120경기", "128경기", "144경기", "162경기"], 2),
    ("프리미어리그에 참가하는 구단 수는?", ["16개", "18개", "20개", "22개"], 2),
    ("축구 정규 경기 시간(연장 제외)은 몇 분일까요?", ["60분", "80분", "90분", "100분"], 2),
    ("농구에서 자유투 한 번이 성공하면 몇 점일까요?", ["1점", "2점", "3점", "0점"], 0),
    ("코로나로 연기되어 열린 도쿄 올림픽은 실제로 몇 년에 열렸을까요?", ["2020년", "2021년", "2022년", "2019년"], 1),
    ("야구에서 스트라이크가 몇 개 쌓이면 삼진 아웃일까요?", ["2개", "3개", "4개", "5개"], 1),
    ("공식 수영 4대 영법에 들어가지 않는 것은?", ["자유형", "배영", "평영", "개헤엄"], 3),
    ("2002 월드컵 한국 대표팀을 이끈 거스 히딩크 감독의 국적은?", ["독일", "스페인", "네덜란드", "벨기에"], 2),
    ("근대 올림픽 제1회 대회(1896년)가 열린 도시는?", ["파리", "런던", "로마", "아테네"], 3),
    ("배구에서 서브로 바로 점수를 내는 것을 무엇이라 할까요?", ["블로킹", "서브 에이스", "리시브", "디그"], 1),
    ("축구에서 한 선수가 한 경기에서 3골을 넣는 것을 무엇이라 할까요?", ["해트트릭", "멀티골", "퍼펙트", "트리플"], 0),
    ("야구에서 홈런을 치면 타자는 몇 개의 루를 돌아 득점할까요?", ["2개", "3개", "4개", "5개"], 2),
]

_decorate = None
_display_name = None


def _conn():
    c = chatstats._conn()
    c.execute("CREATE TABLE IF NOT EXISTS quiz_day (day TEXT, chat_id INTEGER, idx INTEGER, msg_id INTEGER, posted REAL, "
              "revealed INTEGER DEFAULT 0, PRIMARY KEY (day, chat_id))")
    c.execute("CREATE TABLE IF NOT EXISTS quiz_ans (day TEXT, chat_id INTEGER, user_id INTEGER, name TEXT, choice INTEGER, ts REAL, "
              "PRIMARY KEY (day, chat_id, user_id))")
    return c


def cfg():
    chat = settings.get("quiz.chat")
    return {"on": settings.get("quiz.on") == "1", "chat": int(chat) if chat else None,
            "post": int(settings.get("quiz.post_hour", str(POST_HOUR))), "reveal": int(settings.get("quiz.reveal_hour", str(REVEAL_HOUR)))}


def _pick(chat_id):
    """아직 안 낸 문제를 순서대로(섞은 순서) 고르고, 다 냈으면 처음부터 다시"""
    order = list(range(len(QUESTIONS)))
    random.Random(2026).shuffle(order)
    with _conn() as c:
        used = {r[0] for r in c.execute("SELECT idx FROM quiz_day WHERE chat_id=?", (chat_id,))}
    for i in order:
        if i not in used:
            return i
    return order[len(used) % len(order)]


def question_markup(idx, day):
    return InlineKeyboardMarkup([[InlineKeyboardButton(f"{CIRCLED[i]} {opt}", callback_data=f"quiz_{day}_{i}")]
                                 for i, opt in enumerate(QUESTIONS[idx][1])])


def question_text(idx, reveal_hour):
    return (f"🐂 오늘의 퀴즈 🐂\n\n🐂 {QUESTIONS[idx][0]}\n\n아래 버튼으로 정답을 골라 주세요!\n"
            f"🐂 정답 발표는 오늘 {reveal_hour}시, 맞히면 +{POINTS}P! (한 번만 고를 수 있어요)")


async def post_quiz(bot, chat_id):
    day = chatstats.today()
    with _conn() as c:
        if c.execute("SELECT 1 FROM quiz_day WHERE day=? AND chat_id=?", (day, chat_id)).fetchone():
            return None
    idx = _pick(chat_id)
    text = question_text(idx, cfg()["reveal"])
    msg = await bot.send_message(chat_id, text, entities=_decorate(text), reply_markup=question_markup(idx, day))
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO quiz_day (day, chat_id, idx, msg_id, posted, revealed) VALUES (?,?,?,?,?,0)",
                  (day, chat_id, idx, msg.message_id, time.time()))
    return msg


async def answer(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    _, day, choice = q.data.split("_")
    choice = int(choice)
    chat_id = q.message.chat.id
    with _conn() as c:
        row = c.execute("SELECT revealed FROM quiz_day WHERE day=? AND chat_id=?", (day, chat_id)).fetchone()
        if not row or row[0]:
            await q.answer("이미 마감된 퀴즈예요.", show_alert=True)
            return
        old = c.execute("SELECT choice FROM quiz_ans WHERE day=? AND chat_id=? AND user_id=?", (day, chat_id, q.from_user.id)).fetchone()
        if old:
            await q.answer(f"이미 {CIRCLED[old[0]]}번을 골랐어요. 정답은 발표 때 알려 드려요!", show_alert=True)
            return
        c.execute("INSERT INTO quiz_ans VALUES (?,?,?,?,?,?)", (day, chat_id, q.from_user.id, _display_name(q.from_user), choice, time.time()))
    await q.answer(f"{CIRCLED[choice]}번으로 선택했어요! 발표를 기다려 주세요 🎉")


def _fmt_elapsed(sec):
    sec = int(sec)
    if sec < 60:
        return f"{sec}초"
    if sec < 3600:
        return f"{sec // 60}분"
    return f"{sec // 3600}시간 {sec % 3600 // 60}분"


async def reveal(bot, chat_id, day, resend=False):
    """resend=True: 이미 발표한 퀴즈를 포인트 중복 지급 없이, 지금 닉네임으로 다시 올린다."""
    with _conn() as c:
        row = c.execute("SELECT idx, msg_id, posted, revealed FROM quiz_day WHERE day=? AND chat_id=?", (day, chat_id)).fetchone()
        if not row or (row[3] and not resend):
            return False
        c.execute("UPDATE quiz_day SET revealed=1 WHERE day=? AND chat_id=?", (day, chat_id))
        answers = list(c.execute("SELECT user_id, name, choice, ts FROM quiz_ans WHERE day=? AND chat_id=? ORDER BY ts", (day, chat_id)))
    idx, msg_id, posted = row[0], row[1], row[2]
    qtext, opts, ans = QUESTIONS[idx]
    if resend:  # 저장된 이름이 @아이디면 지금 프로필 이름으로 바꿔 둔다
        fresh = []
        for uid, name, ch, ts in answers:
            try:
                name = (await bot.get_chat_member(chat_id, uid)).user.full_name or name
                with _conn() as c:
                    c.execute("UPDATE quiz_ans SET name=? WHERE day=? AND chat_id=? AND user_id=?", (name, day, chat_id, uid))
            except Exception:
                pass
            fresh.append((uid, name, ch, ts))
        answers = fresh
    winners = [(uid, name, ts - posted) for uid, name, ch, ts in answers if ch == ans]
    if not resend:
        for uid, name, _ in winners:
            attend.add_points(chat_id, uid, name, POINTS)
    lines = ["🐂 오늘의 퀴즈 정답 발표 🐂", "", f"🐂 Q. {qtext}", f"🐂 정답: {CIRCLED[ans]} {opts[ans]}", ""]
    if answers:
        lines.append(f"🐂 참여 {len(answers)}명 · 정답 {len(winners)}명")
    else:
        lines.append("🐂 아무도 참여하지 않았어요. 내일은 도전해 보세요!")
    medals = {1: "🥇", 2: "🥈", 3: "🥉"}
    if winners:
        lines += ["", f"🐂 빠른 정답자 (+{POINTS}P)"]
        lines += [f"{medals.get(i, str(i) + '.')} {n} · {_fmt_elapsed(t)}" for i, (_, n, t) in enumerate(winners[:10], 1)]
    text = "\n".join(lines)
    try:  # 원래 문제 글은 버튼을 없애 마감 표시
        await bot.edit_message_reply_markup(chat_id, msg_id, reply_markup=None)
    except Exception:
        pass
    ents = _decorate(text)
    if winners and len(text) <= 1000:
        try:
            card = await asyncio.to_thread(rankcard.render, winners, datetime.now(chatstats.KST).strftime("%m/%d"),
                                           "오늘의 퀴즈 정답자", _fmt_elapsed)
            await bot.send_photo(chat_id, card, caption=text, caption_entities=ents)
            return True
        except Exception:
            log.exception("퀴즈 카드 실패, 글로 대체")
    await bot.send_message(chat_id, text, entities=ents)
    return True


async def loop(bot):
    await asyncio.sleep(50)
    while True:
        try:
            c = cfg()
            if c["on"] and c["chat"]:
                now = datetime.now(chatstats.KST)
                day = chatstats.today()
                with _conn() as db:
                    posted = db.execute("SELECT revealed FROM quiz_day WHERE day=? AND chat_id=?", (day, c["chat"])).fetchone()
                    old = [r[0] for r in db.execute("SELECT day FROM quiz_day WHERE chat_id=? AND revealed=0 AND day<?", (c["chat"], day))]
                for d in old:  # 봇이 꺼져 있어 발표를 놓친 지난 퀴즈
                    await reveal(bot, c["chat"], d)
                if posted is None and now.hour >= c["post"] and now.hour < c["reveal"]:
                    await post_quiz(bot, c["chat"])
                elif posted is not None and not posted[0] and now.hour >= c["reveal"]:
                    await reveal(bot, c["chat"], day)
        except Exception:
            log.exception("퀴즈 반복 처리 실패")
        await asyncio.sleep(60)


async def quiz_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """관리자가 퀴즈를 올릴 방에서 보낸다: on / off / now / reveal / status / hour N / reveal N"""
    u, chat = update.effective_user, update.effective_chat
    if not settings.is_admin(u.id) or chat.type == "private":
        return
    a = ctx.args or []
    sub = a[0].lower() if a else "status"
    c = cfg()
    if sub == "on":
        settings.set_("quiz.chat", str(chat.id)); settings.set_("quiz.on", "1")
        settings.log_change(u.id, u.full_name, "오늘의 퀴즈를 켰어요")
        await update.message.reply_text(f"✅ 이 방에서 오늘의 퀴즈를 켰어요. 매일 {c['post']}시에 올리고 {c['reveal']}시에 정답을 발표해요.")
    elif sub == "off":
        settings.set_("quiz.on", "0")
        settings.log_change(u.id, u.full_name, "오늘의 퀴즈를 껐어요")
        await update.message.reply_text("퀴즈를 껐어요.")
    elif sub == "now":
        m = await post_quiz(ctx.bot, chat.id)
        if m is None:
            await update.message.reply_text("오늘 퀴즈는 이미 올라갔어요.")
    elif sub == "resend":
        await reveal(ctx.bot, chat.id, chatstats.today(), resend=True)
    elif sub == "reveal" and len(a) == 1:
        ok = await reveal(ctx.bot, chat.id, chatstats.today())
        if not ok:
            await update.message.reply_text("발표할 퀴즈가 없거나 이미 발표했어요.")
    elif sub in ("hour", "reveal") and len(a) == 2 and a[1].isdigit() and 0 <= int(a[1]) <= 23:
        settings.set_("quiz.post_hour" if sub == "hour" else "quiz.reveal_hour", a[1])
        await update.message.reply_text(f"{'올리는' if sub == 'hour' else '발표'} 시각을 {a[1]}시로 바꿨어요.")
    else:
        room = "이 방" if c["chat"] == chat.id else (str(c["chat"]) if c["chat"] else "정해지지 않음")
        await update.message.reply_text(f"오늘의 퀴즈: {'켜짐' if c['on'] else '꺼짐'} · 방: {room} · 올리기 {c['post']}시 · 발표 {c['reveal']}시\n"
                                        "명령: /quiz on | off | now | reveal | hour N | reveal N")


def register(app, decorate, display_name):
    global _decorate, _display_name
    _decorate, _display_name = decorate, display_name
    app.add_handler(CallbackQueryHandler(answer, pattern=r"^quiz_\d{4}-\d{2}-\d{2}_[0-3]$"))
    app.add_handler(CommandHandler("quiz", quiz_cmd))
