"""Check a submission file from the command line.

    archcheck SUBMISSION [--submission-id ID] [--json] [--registry FILE]
    python -m archcheck SUBMISSION ...

The packaged registry ships every source as "testing", which is never asked.
To try a source, pass your own copy of the registry with that source set to
"active".

Reads ADES PSV or ADES XML, runs Part A, and prints one line per observation
(or the full results as JSON), then the counts.

Exit codes: 0 when the file was checked (the results are in the output, not
the exit code); 2 when the file or the registry cannot be read.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from archcheck import Checker
from archcheck.registry import load_registry
from archcheck.submissions import read_submission


def main(argv: list[str] | None = None) -> int:
    """Run the check. Return 0 when it ran, 2 when an input cannot be read."""
    p = argparse.ArgumentParser(
        prog="archcheck", description=(__doc__ or "").split("\n")[0]
    )
    p.add_argument("submission", type=Path, help="ADES PSV or XML file")
    p.add_argument("--submission-id", default="", help="prefix for observation ids")
    p.add_argument("--json", action="store_true", help="print full results as JSON")
    p.add_argument(
        "--registry",
        type=Path,
        help="a registry file to use instead of the packaged one",
    )
    args = p.parse_args(argv)

    try:
        read = read_submission(args.submission, submission_id=args.submission_id)
        checker = (
            Checker(registry=load_registry(args.registry))
            if args.registry
            else Checker()
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    batch = checker.check_batch(read.tracklets)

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


if __name__ == "__main__":
    raise SystemExit(main())
