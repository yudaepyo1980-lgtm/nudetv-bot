"""관심 팀: 사용자별로 팀을 저장하고, 그 팀의 오늘/다음 경기를 플래시스코어 일정에서 찾는다."""
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import flashscore

KST = timezone(timedelta(hours=9))
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "userdata.db")
MAX_TEAMS = 5


def _conn():
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS favs (user_id INTEGER, team TEXT, PRIMARY KEY (user_id, team))")
    return c


def list_teams(user_id):
    with _conn() as c:
        return [r[0] for r in c.execute("SELECT team FROM favs WHERE user_id=? ORDER BY rowid", (user_id,))]


def add_team(user_id, team):
    """저장 결과: 'ok' / 'dup' / 'full'"""
    if team in list_teams(user_id):
        return "dup"
    if len(list_teams(user_id)) >= MAX_TEAMS:
        return "full"
    with _conn() as c:
        c.execute("INSERT INTO favs VALUES (?, ?)", (user_id, team))
    return "ok"


def remove_team(user_id, team):
    with _conn() as c:
        c.execute("DELETE FROM favs WHERE user_id=? AND team=?", (user_id, team))


async def _games():
    """앞으로 3일 치 모든 종목 경기 (플래시스코어)"""
    return await flashscore.upcoming(days=3)


def _day(g):
    return datetime.fromtimestamp(g["start"], KST).strftime("%Y-%m-%d")


def _match(g, kw):
    return kw.lower() in f"{g['home']} {g['away']}".lower()


async def exists(keyword):
    """앞으로 3일 안에 이 이름이 들어간 팀의 경기가 있는지"""
    return any(_match(g, keyword) for g in await _games())


def _line(g):
    t = datetime.fromtimestamp(g["start"], KST).strftime("%H:%M")
    st = {"3": "종료", "2": "🔴LIVE"}.get(g["status"], "")
    live = g["status"] in ("2", "3") and g["hs"] != "" and g["as"] != ""
    score = f"{g['hs']} : {g['as']}" if live else "vs"
    return f"{t} {g['home']} {score} {g['away']} {st}".rstrip()


async def summary(teams):
    """관심 팀별 오늘 경기, 없으면 다음 경기"""
    games = await _games()
    today = datetime.now(KST).strftime("%Y-%m-%d")
    out = []
    for kw in teams:
        mine = [g for g in games if _match(g, kw)]
        todays = [g for g in mine if _day(g) == today]
        out.append(f"\n🐂 {kw}")
        if todays:
            out += [_line(g) for g in todays]
            continue
        later = [g for g in mine if _day(g) > today]
        if later:
            n = later[0]
            out.append(f"오늘 경기 없음 · 다음 {_day(n)[5:].replace('-', '.')} {_line(n)}")
        else:
            out.append("앞으로 3일 안에 예정된 경기가 없어요.")
    return "\n".join(out)
