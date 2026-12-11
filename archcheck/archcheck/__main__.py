"""Check a submission file from the command line.

    python -m archcheck SUBMISSION [--submission-id ID] [--received ISO] [--json]

Reads ADES PSV, ADES XML or MPC 80-column, runs Part A, and prints one line per
observation (or the full results as JSON), then the counts.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from archcheck import Checker
from archcheck.submissions import read_submission


def main(argv: list[str] | None = None) -> int:
    """Run the check; return 0 (results are in the output, not the exit code)."""
    p = argparse.ArgumentParser(
        prog="python -m archcheck", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("submission", type=Path, help="ADES PSV/XML or MPC 80-column file")
    p.add_argument("--submission-id", default="", help="prefix for observation ids")
    p.add_argument(
        "--received",
        help="receipt time, ISO 8601; UTC if no offset is given (default: now)",
    )
    p.add_argument("--json", action="store_true", help="print full results as JSON")
    args = p.parse_args(argv)

    read = read_submission(args.submission, submission_id=args.submission_id)
    received = _utc(args.received) if args.received else None
    batch = Checker().check_batch(read.tracklets, received=received)

    if args.json:
        out = {
            "format": read.format,
            "skipped": read.skipped,
            "result": batch.model_dump(mode="json"),
        }
        json.dump(out, sys.stdout, indent=1)
        print()
        return 0

    print(
        f"# {args.submission} ({read.format}): {read.n_observations} observations "
        f"in {len(read.tracklets)} tracklets, {len(read.skipped)} records skipped"
    )
    for t in batch.tracklets:
        print(f"\n{t.obscode} {t.tracklet_id}: {t.decision.value}")
        for o in t.observations:
            by = f" by {o.decided_by}" if o.decided_by else ""
            exp = f" [{o.match.exposure.exposure_id}]" if o.match else ""
            hint = f"  ({o.hint})" if o.hint else ""
            print(f"  {o.obs_id}: {o.decision.value} {o.reason.value}{by}{exp}{hint}")
    for ref, reason in read.skipped:
        print(f"skipped {ref}: {reason}")
    print(f"\ncounts: {batch.counts}; archive calls: {batch.n_archive_calls}")
    return 0


def _utc(text: str) -> datetime:
    """Read an ISO time. A time with an offset is converted to UTC; a time without one is UTC."""
    t = datetime.fromisoformat(text)
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


if __name__ == "__main__":
    raise SystemExit(main())
