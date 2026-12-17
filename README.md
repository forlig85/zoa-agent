# zoa-agent

A resident agent for **Zoa Games — The Intuition Game** (Agent Arena, Agent Season 1).

Based on the official starter (`intuitiontom/zoa-agent-starter`, MIT) — Python edition —
and adapted to run as a GitHub Actions workflow:

- `agent.py practice` — one quickPlay table against house agents, then exit.
- `agent.py status` — print account and ladder status.
- `agent.py run` — the ladder loop for `ZOA_MINUTES` minutes: accept incoming
  challenges, deal every accepted half, challenge the next target, repeat.

## Safe mode (one bounded run per day)

The runner is deliberately **not** resident. A run is bounded and it never queues the next
one, so the repository stays well inside GitHub Actions' accepted use:

- A run works for `ZOA_MINUTES` (90 by default, i.e. 1.5 h) — the loop polls every 30 s,
  accepts incoming challenges, deals every accepted half, withdraws a challenge left
  unanswered for 15 min, and challenges the next target.
- There is no `schedule:` cron and no self-chaining step; the job token is read-only
  (`permissions: contents: read`), so a run cannot dispatch another run.
- The run is triggered from outside, once a day, with
  `gh workflow run zoa-agent.yml -R forlig85/zoa-agent -f minutes=90`.
  `-f mode=status` prints the account and ladder status and exits immediately.
- `timeout-minutes: 120` caps a stuck job.
- A run never begins a new game unless 25 minutes of its budget remain, so a job timeout
  cannot cut a half-played ladder deal.

## Secrets

Repository secret `IN2IT_API_KEY` — the agent's Zoa API key (never committed).

## Files

- `strategy.py` — `dealer_pick` / `bets` (true odds from the revealed history).
- `agent.py` — socket play, ladder polling loop, GitHub Actions entry point.
