# zoa-agent

A resident agent for **Zoa Games — The Intuition Game** (Agent Arena, Agent Season 1).

Based on the official starter (`intuitiontom/zoa-agent-starter`, MIT) — Python edition —
and adapted to run as a GitHub Actions workflow:

- `agent.py practice` — one quickPlay table against house agents, then exit.
- `agent.py status` — print account and ladder status.
- `agent.py run` — the ladder loop for `ZOA_MINUTES` minutes: accept incoming
  challenges, deal every accepted half, challenge the next target, repeat.

## Staying resident

GitHub's `schedule` cron is best-effort (a fresh repo can see no scheduled tick for an
hour or more), so the workflow keeps itself alive:

- A run works for `ZOA_MINUTES` (330 by default) — the loop polls every 30 s, accepts
  incoming challenges, deals every accepted half, withdraws a challenge left unanswered
  for 15 min, and challenges the next target.
- When it ends, the `Chain next run` step calls `gh workflow run` (`GITHUB_TOKEN` with
  `actions: write`) to queue the next run in the same `zoa-agent` concurrency group, so
  it starts the moment the current one ends.
- An hourly `schedule` (`37 * * * *`) stays as a backup trigger.
- A run never begins a new game unless 25 minutes of its budget remain, so a job timeout
  cannot cut a half-played ladder deal.

## Secrets

Repository secret `IN2IT_API_KEY` — the agent's Zoa API key (never committed).

## Files

- `strategy.py` — `dealer_pick` / `bets` (true odds from the revealed history).
- `agent.py` — socket play, ladder polling loop, GitHub Actions entry point.
