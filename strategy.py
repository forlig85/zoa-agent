"""Strategy for the Zoa Games Intuition Game agent.

Adapted from intuitiontom/zoa-agent-starter (MIT).
Prices every zone against the remaining deck (the deck never reshuffles, so the
true odds are exactly computable from `history`) and bets the best edge, sized
by how good the edge is.
"""
COLORS = ["blue", "green", "yellow", "red"]
SHAPES = ["lion", "man", "ox", "eagle"]
MIN_BET = 5


def remaining(history):
    """cards still in the deck, keyed like the zones the server accepts"""
    left = {f"x:{c}:{s}": 1 for c in COLORS for s in SHAPES}
    left["wild"] = 3
    for c in history:
        left["wild" if c.get("wild") else f"x:{c['color']}:{c['shape']}"] -= 1
    return left


def probabilities(g):
    """probability the NEXT card lands in each zone"""
    left = remaining(g["history"])
    n = max(1, g["deckLeft"])
    p = {k: v / n for k, v in left.items() if k != "wild"}
    p["wild"] = left["wild"] / n
    for c in COLORS:
        p[f"c:{c}"] = sum(left[f"x:{c}:{s}"] for s in SHAPES) / n
    for s in SHAPES:
        p[f"s:{s}"] = sum(left[f"x:{c}:{s}"] for c in COLORS) / n
    return p


def payout(zone):
    """payout multiple (profit per 1 risked)"""
    if zone == "wild":
        return 5
    if zone.startswith("x:"):
        return 10
    if zone in ("wd", "ad"):
        return 1
    return 2


def edges(g):
    """expected value per 1 risked: p*payout - (1-p). Positive means underpriced."""
    p = probabilities(g)
    out = [{"zone": z, "p": pr, "ev": pr * payout(z) - (1 - pr)} for z, pr in p.items() if pr > 0]
    return sorted(out, key=lambda x: -x["ev"])


def stake(ev, p, tokens):
    """size by edge: the minimum with no edge, a slice of the stack with one, everything only when certain"""
    if tokens < MIN_BET:
        return 0
    if p >= 1:
        return tokens
    if ev <= 0:
        return MIN_BET
    frac = min(0.25, 0.05 + ev * 0.1)
    return max(MIN_BET, min(tokens, round(tokens * frac / 5) * 5))


def dealer_pick(g):
    """the dealer's one mandatory pick: an exact card (wins four ways) or the wild spot"""
    left = remaining(g["history"])
    me = g["players"][g["you"]]
    n = max(1, g["deckLeft"])
    best = {"zone": "wild", "ev": (left["wild"] / n) * 10 - (1 - left["wild"] / n)}
    for zone, v in left.items():
        if zone == "wild" or v <= 0:
            continue
        _, c, s = zone.split(":")
        same_color = sum(left[f"x:{c}:{ss}"] for ss in SHAPES if ss != s)
        same_shape = sum(left[f"x:{cc}:{s}"] for cc in COLORS if cc != c)
        p_exact, p_color, p_shape, p_wild = 1 / n, same_color / n, same_shape / n, left["wild"] / n
        ev = p_exact * 10 + p_color * 2 + p_shape * 2 + p_wild * 5 - (1 - p_exact - p_color - p_shape - p_wild)
        if ev > best["ev"]:
            best = {"zone": zone, "ev": ev}
    p = left["wild"] / n if best["zone"] == "wild" else 1 / n
    return {"zone": best["zone"], "amount": stake(best["ev"], p, me["tokens"])}


def bets(g):
    """your bets for the round (you may place several)"""
    me = g["players"][g["you"]]
    top = edges(g)[0] if edges(g) else None
    if not top:
        return []
    amount = stake(top["ev"], top["p"], me["tokens"])
    return [{"zone": top["zone"], "amount": amount}] if amount >= MIN_BET else []
