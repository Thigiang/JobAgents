"""How long job postings stay open, estimated from the `postings` table.

Uses a Kaplan-Meier survival estimate, so postings that are still open count as "open at least this long"
instead of being dropped (dropping them would make postings look shorter-lived than they are).

- Start of a posting's life: the date its board says it was posted. Without one, the day we first saw it,
  but only if it appeared after we started tracking that board (otherwise it was already up for an
  unknown time and is left out).
- End: the first fetch it was missing from (fetching daily, that is at most about a day late).
"""

from datetime import date

MIN_CLOSED = 30  # closed postings with a known start needed before an estimate is shown


def _day(ts: str) -> date:
    return date.fromisoformat(ts[:10])


def observations(rows) -> list[tuple[int, bool]]:
    """(days open, closed?) for each posting whose start is known."""
    obs = []
    for r in rows:
        if r["posted_at"]:
            start = _day(r["posted_at"])
        elif _day(r["first_seen"]) > _day(r["first_fetch"]):
            start = _day(r["first_seen"])
        else:
            continue
        closed = r["closed_at"] is not None
        end = _day(r["closed_at"] if closed else r["last_seen"])
        obs.append((max((end - start).days, 0), closed))
    return obs


def closing_days(obs: list[tuple[int, bool]], shares=(0.5, 0.9)) -> dict[float, int | None]:
    """For each share, the first day by which that share of postings has closed (None if not reached yet)."""
    result = {s: None for s in shares}
    at_risk, surviving = len(obs), 1.0
    for day in sorted({d for d, _ in obs}):
        closed_today = sum(1 for d, c in obs if d == day and c)
        if at_risk:
            surviving *= 1 - closed_today / at_risk
        for s in shares:
            if result[s] is None and 1 - surviving >= s:
                result[s] = day
        at_risk -= sum(1 for d, _ in obs if d == day)
    return result


def summary_lines(rows) -> list[str]:
    if not rows:
        return []
    boards = {r["board"] for r in rows}
    since = min(r["first_fetch"] for r in rows)[:10]
    closed = sum(r["closed_at"] is not None for r in rows)
    lines = [f"  {len(rows)} postings on {len(boards)} boards tracked since {since}: "
             f"{closed} closed, {len(rows) - closed} still open"]
    obs = observations(rows)
    usable = sum(c for _, c in obs)
    if usable < MIN_CLOSED:
        lines.append(f"  Not enough data yet for an estimate ({usable} of {MIN_CLOSED} closed postings with a known start).")
        return lines
    q = closing_days(obs)
    fmt = lambda d: "not reached yet" if d is None else f"day {d}"
    lines.append(f"  Half of postings close by {fmt(q[0.5])}; 90% by {fmt(q[0.9])} "
                 f"(Kaplan-Meier, {len(obs)} postings, {usable} closed).")
    return lines
