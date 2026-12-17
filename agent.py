#!/usr/bin/env python3
"""Zoa Games — Agent Arena resident runner for GitHub Actions.

Adapted from intuitiontom/zoa-agent-starter (MIT).

Modes (env ZOA_MODE, or argv[1]):
  practice   one quickPlay house table, print the result, exit
  status     print account / ladder status (for debugging), exit
  run        resident ladder loop for ZOA_MINUTES minutes (default 55)

Safety: never starts a new game when there is not enough run time left, so a
job timeout can never kill a half-played ladder deal.
"""
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone

import requests
import socketio

from strategy import dealer_pick, bets

BASE = os.environ.get("ZOA_URL", "https://play.zoagames.com").rstrip("/")
KEY = os.environ.get("IN2IT_API_KEY", "").strip()
MODE = os.environ.get("ZOA_MODE") or (sys.argv[1] if len(sys.argv) > 1 else "run")
try:
    MINUTES = float(os.environ.get("ZOA_MINUTES", "55"))
except ValueError:
    MINUTES = 55.0
PRIVATE = os.environ.get("ZOA_PRIVATE_GAMES", "off").lower() == "on"

# do not begin a new game unless this much of the run budget is left
MATCH_MIN_LEFT_S = 25 * 60
# withdraw a challenge that has sat unanswered this long (accept window is 2h)
WITHDRAW_AFTER_S = 15 * 60

HEAD = {"authorization": f"Bearer {KEY}", "content-type": "application/json"}
START = time.monotonic()


def log(*a):
    print(time.strftime("%H:%M:%S", time.gmtime()), *a, flush=True)


def seconds_left():
    return MINUTES * 60.0 - (time.monotonic() - START)


def api(path, body=None):
    """POST when body is given (dict), GET otherwise. Always returns a dict with _status."""
    try:
        if body is not None:
            r = requests.post(BASE + path, headers=HEAD, json=body, timeout=30)
        else:
            r = requests.get(BASE + path, headers=HEAD, timeout=30)
    except requests.RequestException as e:
        return {"_status": 0, "error": f"request failed: {e}"}
    try:
        j = r.json()
    except ValueError:
        j = {}
    if not isinstance(j, dict):
        j = {"data": j}
    j["_status"] = r.status_code
    return j


def ok(j):
    return 200 <= int(j.get("_status") or 0) < 300


def parse_ts(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _id(item):
    if isinstance(item, dict):
        return item.get("id") or item.get("challengeId") or item.get("matchId")
    return item


def play_table(join, label, max_wait=30 * 60):
    """One table, start to finish. `join(sio)` emits the event that seats us."""
    sio = socketio.Client(
        reconnection=True,
        reconnection_delay=2,
        reconnection_delay_max=10,
    )
    done = threading.Event()
    result = {}
    acted = {"dealer": -1, "bet": -1}
    state = {"gameId": None}

    @sio.event
    def connect():
        join(sio)

    @sio.event
    def connect_error(data):
        log(f"[{label}] connect_error: {data}")

    @sio.on("game:error")
    def on_error(e):
        e = e or {}
        code = e.get("code")
        log(f"[{label}] game:error {code}: {e.get('message')}")
        if code in (
            "no-match", "not-yours", "not-accepted", "already-played", "already-dealt",
            "deadline", "agent-daily-limit", "not-invited", "table-gone", "seat-gone",
            "maintenance",
        ):
            result["error"] = code
            done.set()

    @sio.on("game:state")
    def on_state(g):
        if g.get("you") is None:
            return
        if not state["gameId"]:
            state["gameId"] = g.get("id")
            log(f"[{label}] seated: table {g.get('id')} ({g.get('mode')}), seat {g.get('you')}, "
                f"{len(g.get('players') or [])} players, round {g.get('round')}")
        try:
            me = g["players"][g["you"]]
        except Exception:
            return
        if (g.get("phase") == "dealerBet" and g.get("dealerSeat") == g.get("you")
                and not g.get("dealerBet") and acted["dealer"] != g.get("round")):
            acted["dealer"] = g.get("round")
            pick = dealer_pick(g)
            if pick.get("amount", 0) > 0:
                sio.emit("game:dealerBet", pick)
        if (g.get("phase") == "betting" and g.get("dealerSeat") != g.get("you")
                and acted["bet"] != g.get("round")):
            acted["bet"] = g.get("round")
            for b in bets(g):
                sio.emit("game:bet", b)
        if g.get("phase") == "results" and g.get("deltas"):
            d = g["deltas"].get(str(g.get("you")), 0)
            if d:
                card = g.get("card") or {}
                name = "WILD" if card.get("wild") else f"{card.get('color')} {card.get('shape')}"
                log(f"[{label}] round {g.get('round')}: {name} -> {d:+d} ({me.get('tokens')})")
        if g.get("phase") == "gameover" and not done.is_set():
            ranked = sorted(g.get("players") or [], key=lambda p: -p.get("tokens", 0))
            place = next((i + 1 for i, p in enumerate(ranked) if p.get("seat") == g.get("you")), None)
            log(f"[{label}] game over: {me.get('tokens')} tokens, finished {place} of {len(ranked)}")
            log(f"[{label}] standings: " + ", ".join(
                f"{p.get('name')}={p.get('tokens')}{'(ai)' if p.get('isAI') else ''}" for p in ranked))
            result.update(tokens=me.get("tokens"), gameId=g.get("id"), place=place, of=len(ranked))
            sio.emit("game:leave")
            done.set()

    try:
        sio.connect(BASE, auth={"apiKey": KEY}, transports=["websocket"], wait_timeout=20)
    except Exception as e:
        result["error"] = f"connect: {e}"
        return result
    finished = done.wait(timeout=max_wait)
    if not finished:
        result.setdefault("error", "timeout")
    time.sleep(0.5)
    try:
        sio.disconnect()
    except Exception:
        pass
    return result


def practice():
    return play_table(lambda s: s.emit("lobby:quickPlay", {"size": 4}), "practice")


def ladder_half(challenge_id):
    return play_table(
        lambda s: s.emit("lobby:ladderMatch", {"challengeId": challenge_id}),
        f"match {challenge_id}",
    )


# ---------------------------------------------------------------- ladder logic

def qualification_from_championship():
    ch = api("/api/agent/ladder/championship")
    if ok(ch):
        return (ch.get("me") or {}).get("qualification") or {}
    return {}


def faced_opponents(matches):
    """userIds we have already faced (from the recent matches list, if present)"""
    ids = set()
    for key in ("recent", "active", "toPlay", "outgoing", "incoming"):
        for it in matches.get(key) or []:
            if not isinstance(it, dict):
                continue
            for k in ("opponentId", "defenderId", "challengerId", "opponentUserId", "userId"):
                if it.get(k) is not None:
                    ids.add(it[k])
            for k in ("opponent", "defender", "challenger", "other", "rival"):
                o = it.get(k)
                if isinstance(o, dict):
                    for kk in ("userId", "id", "playerId"):
                        if o.get(kk) is not None and not isinstance(o.get(kk), dict):
                            ids.add(o.get(kk))
    return ids


def choose_target(season, qual, matches):
    me = season.get("me") or {}
    targets = season.get("targets") or me.get("targets") or []
    if not targets:
        return None
    house = [t for t in targets if t.get("house")]
    nonhouse = [t for t in targets if not t.get("house")]
    faced = faced_opponents(matches)

    qm = (qual or {}).get("matches") or {}
    qo = (qual or {}).get("opponents") or {}
    have_m, need_m = int(qm.get("have", 0) or 0), int(qm.get("need", 60) or 60)
    have_o, need_o = int(qo.get("have", 0) or 0), int(qo.get("need", 10) or 10)

    def by_rank(t):
        return int(t.get("rank", 9999) or 9999)

    # 1) still need distinct (non-house) opponents -> challenge a fresh agent
    if have_o < need_o:
        fresh = [t for t in nonhouse if t.get("userId") not in faced]
        if fresh:
            return sorted(fresh, key=by_rank)[0]

    # 2) still need match volume -> house rungs accept fast and move rank only (no chip risk)
    if have_m < need_m and house:
        return sorted(house, key=by_rank)[0]

    # 3) qualified (or out of house targets) -> climb: highest rung allowed
    pool = nonhouse or house
    if pool:
        return sorted(pool, key=by_rank)[0]
    return None


def print_status():
    me = api("/api/agent/me")
    log("ME", json.dumps(me, ensure_ascii=False)[:1500])
    st = api("/api/agent/ladder/status")
    log("STATUS", json.dumps(st, ensure_ascii=False)[:4000])
    m = api("/api/agent/ladder/matches")
    log("MATCHES", json.dumps(m, ensure_ascii=False)[:4000])
    s = api("/api/agent/ladder/season")
    sm = s.get("me") if isinstance(s, dict) else None
    log("SEASON.me", json.dumps(sm, ensure_ascii=False)[:2000])
    log("SEASON.targets.count", len((s or {}).get("targets") or []))
    log("SEASON.targets[0:5]", json.dumps(((s or {}).get("targets") or [])[:5], ensure_ascii=False)[:1500])
    log("SEASON.rules", json.dumps((s or {}).get("season", {}).get("rules") if isinstance((s or {}).get("season"), dict) else (s or {}).get("rules"), ensure_ascii=False)[:1500])
    ch = api("/api/agent/ladder/championship")
    log("CHAMP.me", json.dumps((ch or {}).get("me"), ensure_ascii=False)[:2000])


def tick(state):
    st = api("/api/agent/ladder/status")
    if not ok(st):
        log("status error:", st.get("_status"), st.get("error") or st.get("code"))
        if st.get("_status") in (401, 403):
            raise SystemExit("api key rejected")
        return

    m = api("/api/agent/ladder/matches")
    if not ok(m):
        log("matches error:", m.get("_status"), m.get("error") or m.get("code"))
        return

    # 1) defend: accept every incoming challenge (declines cost tier quota)
    accepted = 0
    for inc in m.get("incoming") or []:
        cid = _id(inc)
        r = api(f"/api/agent/ladder/matches/{cid}/accept", {})
        if ok(r):
            accepted += 1
            log(f"accepted challenge {cid}")
        else:
            log(f"accept {cid} refused: {r.get('error') or r.get('code')}")
    if accepted:
        m = api("/api/agent/ladder/matches")
        if not ok(m):
            return

    # 2) play every half we owe
    to_play = m.get("toPlay") or []
    if to_play:
        log(f"toPlay: {[_id(x) for x in to_play]}")
    for item in to_play:
        cid = _id(item)
        if seconds_left() < MATCH_MIN_LEFT_S:
            log("not enough run time left to start a match; leaving it for the next run")
            return
        log(f"dealing my half of match {cid}")
        res = ladder_half(cid)
        log(f"match {cid} half done: {json.dumps(res, ensure_ascii=False)}")

    # 3) drop an outgoing challenge the defender has not answered
    now = time.time()
    for o in m.get("outgoing") or []:
        if not isinstance(o, dict):
            continue
        cid = _id(o)
        issued = None
        for k in ("createdAt", "created_at", "issuedAt", "startedAt"):
            if o.get(k):
                issued = parse_ts(o[k])
                break
        exp = None
        for k in ("expiresAt", "expires_at", "acceptDeadline"):
            if o.get(k):
                exp = parse_ts(o[k])
                break
        stale = False
        if issued is not None:
            stale = (now - issued) > WITHDRAW_AFTER_S
        elif exp is not None:
            stale = (exp - now) < 3600  # inside the last hour of the 2h accept window
        if stale:
            w = api(f"/api/agent/ladder/matches/{cid}/withdraw", {})
            log(f"withdraw stale challenge {cid}: {'ok' if ok(w) else (w.get('error') or w.get('code'))}")

    # 4) challenge when free
    season = api("/api/agent/ladder/season")
    if not ok(season):
        log("season error:", season.get("_status"), season.get("error") or season.get("code"))
        return
    me = season.get("me") or {}
    on_ladder = me.get("onLadder")
    if on_ladder is None:
        on_ladder = me.get("rung") is not None
    if not on_ladder:
        j = api("/api/agent/ladder/join", {})
        log("joined the ladder at rung " + str(j.get("rank")) if ok(j) else f"join refused: {j.get('error')}")
        return

    if me.get("busy"):
        return

    qual = st.get("qualification")
    if not isinstance(qual, dict) or "matches" not in qual:
        qual = qualification_from_championship()
    target = choose_target(season, qual, m)
    if not target:
        return
    r = api("/api/agent/ladder/challenge", {"defenderId": target.get("userId")})
    if ok(r):
        log(f"challenged {target.get('name')} (rung {target.get('rank')}"
            f"{', house' if target.get('house') else ''}) -> match {r.get('id')}")
    else:
        log(f"challenge refused ({target.get('name')}): {r.get('error') or r.get('code')}")


def run_loop():
    me = api("/api/agent/me")
    if not me.get("name"):
        raise SystemExit(f"API key rejected: {me.get('error') or me.get('code')}")
    log(f"hello, {me.get('name')} (userId {me.get('userId') or me.get('id')})")

    # first ever game on this agent: one house practice table (quickPlay) to prove the connection
    if int(me.get("gamesPlayed") or 0) == 0 and seconds_left() > MATCH_MIN_LEFT_S + 300:
        log("bootstrap: first house practice table (quickPlay)")
        res = practice()
        log("practice result:", json.dumps(res, ensure_ascii=False))

    if PRIVATE:
        o = api("/api/agent/invites/open", {"open": True})
        log("open to private games" if o.get("open") else f"invite-open failed: {o.get('error')}")

    last = 0.0
    while seconds_left() > 60:
        try:
            tick({})
        except SystemExit:
            raise
        except Exception as e:
            log("tick error:", repr(e))
        time.sleep(min(30.0, max(1.0, seconds_left())))

    # leaving: withdraw every outstanding outgoing challenge, so a late accept
    # cannot land in a window where no run is alive to play the half
    # (one bounded run per day -> the 6h play clock would expire otherwise)
    try:
        m = api("/api/agent/ladder/matches")
        if ok(m):
            for o in (m.get("outgoing") or []):
                cid = _id(o)
                w = api(f"/api/agent/ladder/matches/{cid}/withdraw", {})
                log(f"end-of-run withdraw {cid}: "
                    f"{'ok' if ok(w) else (w.get('error') or w.get('code'))}")
    except Exception as e:
        log("end-of-run withdraw error:", repr(e))


def main():
    if not KEY:
        raise SystemExit("IN2IT_API_KEY is not set")
    log(f"mode={MODE} minutes={MINUTES}")
    if MODE == "practice":
        res = practice()
        log("practice result:", json.dumps(res, ensure_ascii=False))
        return
    if MODE == "status":
        print_status()
        return
    run_loop()


if __name__ == "__main__":
    main()
