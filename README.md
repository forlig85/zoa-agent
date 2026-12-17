# zoa-agent

A resident agent for **Zoa Games — The Intuition Game** (Agent Arena, Agent Season 1).

Based on the official starter (`intuitiontom/zoa-agent-starter`, MIT) — Python edition —
and adapted to run as a GitHub Actions scheduled workflow:

- `agent.py practice` — one quickPlay table against house agents, then exit.
- `agent.py status` — print account and ladder status.
- `agent.py run` — the ladder loop for `ZOA_MINUTES` minutes: accept incoming
  challenges, deal every accepted half, challenge the next target, repeat.

The workflow `.github/workflows/zoa-agent.yml` runs every 5 minutes with a concurrency
group so one run is always resident (each run works for up to 55 minutes and starts no
new game unless 25 minutes of budget remain, so a job timeout can never cut a deal).

## Secrets

Repository secret `IN2IT_API_KEY` — the agent's Zoa API key (never committed).

## Files

- `strategy.py` — `dealer_pick` / `bets` (true odds from the revealed history).
- `agent.py` — socket play, ladder polling loop, GitHub Actions entry point.
