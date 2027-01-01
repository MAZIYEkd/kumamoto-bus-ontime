"""How often is a change of bus missed?

The question: I get off line A at a stop and want line B, which leaves N minutes later by the
timetable. How often is it gone when I get there?

Each run of A is paired with the run of B that is due closest to "A's due time + N minutes"
on the same day, at most half an hour away. Both buses' real lateness that day is then put
on a gap of exactly N minutes. Pairing within the day matters: when snow or a football match
delays A, B is often late as well, and two separate averages would hide that.
"""

from __future__ import annotations

import random
from bisect import bisect_left
from itertools import pairwise
from statistics import median

CAN_ALIGHT, CAN_BOARD = 1, 2
NOT_SEEN, NOT_WATCHED = 0, 6
MAX_SHIFT_MIN = 30
# Below this many days resampling days says nothing useful, so no interval is given.
MIN_DAYS_FOR_INTERVAL = 7
MIN_PAIRS = 10
RESAMPLES = 2000
# The answer also says how it would have gone with other transfer times.
OTHER_MINUTES = (1, 2, 3, 5, 7, 10, 15, 20)


def bucket_key(place: str) -> str:
    """File with the passings at a stop. A hundred files instead of 3,000, because every one
    of them is written again each night."""
    return f"serve/places/{place[-2:]}.json.gz"


def _runs(group: dict, flag: int, days: set[int]) -> dict[int, list[tuple]]:
    """day -> [(due minute, late seconds or None, source)], in due order."""
    by_day: dict[int, list[tuple]] = {}
    rows = zip(
        group["day"], group["due"], group["late"], group["source"], group["use"], strict=True
    )
    for day, due, late, source, use in rows:
        if use & flag and day in days:
            by_day.setdefault(day, []).append((due, late, source))
    return by_day


def _closest(runs: list[tuple], minute: int) -> tuple | None:
    i = bisect_left(runs, minute, key=lambda r: r[0])
    # On a tie the later bus: the rider has at least the time asked for.
    near = sorted(runs[max(0, i - 1) : i + 1], key=lambda r: (abs(r[0] - minute), -r[0]))
    return near[0] if near and abs(near[0][0] - minute) <= MAX_SHIFT_MIN else None


def _interval(per_day: list[tuple[int, int]]) -> tuple[float, float] | None:
    """95% interval of missed/pairs from resampling whole days: runs of one day are not
    independent, so single pairs must not be resampled."""
    if len(per_day) < MIN_DAYS_FOR_INTERVAL:
        return None
    # A fixed seed: the same question gets the same answer.
    rng = random.Random(1)
    shares = []
    for _ in range(RESAMPLES):
        sample = rng.choices(per_day, k=len(per_day))
        pairs = sum(n for n, _ in sample)
        shares.append(sum(m for _, m in sample) / pairs)
    shares.sort()
    return shares[int(0.025 * RESAMPLES)], shares[int(0.975 * RESAMPLES) - 1]


def _count(a_runs: dict, b_runs: dict, minutes: int, walk_s: int) -> dict:
    per_day: list[tuple[int, int]] = []
    unknown = {"a_no_time": 0, "b_not_seen": 0, "b_no_time": 0, "no_b_within_30min": 0}
    zero = carried = 0
    for day, runs in sorted(a_runs.items()):
        others = b_runs.get(day, [])
        pairs = missed = 0
        for due, late_a, source_a in runs:
            if late_a is None:
                unknown["a_no_time"] += source_a != NOT_WATCHED
                continue
            b = _closest(others, due + minutes)
            if b is None:
                unknown["no_b_within_30min"] += 1
                continue
            _, late_b, source_b = b
            if late_b is None:
                unknown["b_not_seen" if source_b == NOT_SEEN else "b_no_time"] += 1
                continue
            pairs += 1
            zero += source_b == 3
            carried += source_a == 4
            missed += late_a + walk_s > minutes * 60 + late_b
        if pairs:
            per_day.append((pairs, missed))
    return {
        "per_day": per_day,
        "n": sum(p for p, _ in per_day),
        "missed": sum(m for _, m in per_day),
        "left_out": unknown,
        # Pairs whose B may have left earlier than assumed, and whose A has an assumed time.
        "b_on_time_or_early": zero,
        "a_last_stop": carried,
    }


def missed_transfer(
    arriving: dict, leaving: dict, days: set[int], minutes: int, walk_s: int
) -> dict:
    a_runs = _runs(arriving, CAN_ALIGHT, days)
    b_runs = _runs(leaving, CAN_BOARD, days)
    counts = _count(a_runs, b_runs, minutes, walk_s)
    per_day, n, missed = counts.pop("per_day"), counts["n"], counts["missed"]
    interval = _interval(per_day)
    waits = []
    for runs in b_runs.values():
        dues = sorted({r[0] for r in runs})
        waits += [y - x for x, y in pairwise(dues)]
    others = [(m, _count(a_runs, b_runs, m, walk_s)) for m in OTHER_MINUTES]
    return {
        **counts,
        "share": round(missed / n, 4) if n else None,
        "days": len(per_day),
        "interval95": [round(x, 4) for x in interval] if interval else None,
        "enough": n >= MIN_PAIRS,
        # If it is missed: the usual gap to the next bus of line B.
        "next_bus_min": median(waits) if waits else None,
        "by_minutes": [[m, c["n"], c["missed"]] for m, c in others],
    }
