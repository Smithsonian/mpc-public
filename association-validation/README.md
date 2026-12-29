# association-validation

When the Minor Planet Center (MPC) receives detections that do not belong to any known
object, it must decide what to do with them. This package makes that decision. Each
tracklet gets one of these grades:

| Grade | Meaning |
|---|---|
| **IOD** | Worth an initial orbit determination: try to compute an orbit |
| **ITF** | Not enough for an orbit yet, but worth keeping in the Isolated Tracklet File |
| **ITF_WITH_PARTIAL_REJECTION** | Some detections are worth keeping in the ITF, and the others are rejected. *Version zero never gives this grade.* |
| **REJECT** | Not enough detections to keep |

**Status: version zero (0.0.1.dev0).** The MPC does not use this package yet. Version zero
only counts detections and nights. It does not check whether the detections really belong to
one object. A statistical method is planned (see [What comes next](#what-comes-next)).

This is stage 3 (linkage) of
[how archival observations are validated](https://docs.minorplanetcenter.net/mpc-ops-docs/archival-submissions/how-archival-observations-are-validated/).

## The rules of version zero

The package asks two separate questions.

**Is the group worth an IOD?** (`IodCountRule`) Yes, if the whole group has:

- 6 or more detections;
- on 3 or more nights;
- with an arc of 1 day or more, from the first detection to the last.

A night is a UTC date. A tracklet counts on the date of its first detection. A tracklet with
only one detection does not add a night.

If the answer is yes, every tracklet in the group gets **IOD**, small ones too.

**Is the tracklet worth keeping in the ITF?** (`ItfCountRule`) This is asked only if the group
is not worth an IOD, and for each tracklet alone. Yes, if the tracklet has 3 or more
detections. Then it gets **ITF**. If not, it gets **REJECT**.

A tracklet that is in the ITF already is never rejected.

IOD means only that an orbit fit is worth trying. The MPC's
[acceptance criteria](https://docs.minorplanetcenter.net/mpc-ops-docs/identifications/acceptance-criteria/)
say what the fitted orbit needs before the MPC accepts it.

## Example

```python
from datetime import datetime

from association_validation import Detection, grade_tracklets

group = {
    "trk_a": [Detection(datetime(2028, 1, 23, 10, m)) for m in (0, 20, 40)],
    "trk_b": [Detection(datetime(2028, 1, 24, 10, m)) for m in (0, 20)],
}
for tracklet_id, result in grade_tracklets(group).items():
    print(tracklet_id, result.grade, "-", result.reason)

# trk_a itf - 3 detection(s) in the tracklet (at least 3 needed)
# trk_b reject - 2 detection(s) in the tracklet (at least 3 needed)
```

`result.rule` gives the name of the rule that decided, for example `itf-count-v0`.

`result.rejected` gives the detections to reject, by their position in the tracklet (the first
is 0). For `trk_b` above it is `(0, 1)`.

## Rejecting a part of a tracklet

Imagine a tracklet with four detections on one night and one detection on the next night. The
four detections are worth keeping. The single one may belong to a different object. A future
rule could keep the four and reject the one. The grade is then ITF_WITH_PARTIAL_REJECTION, and
`result.rejected` is `(4,)`.

Version zero cannot do this: it keeps all five. (If the two nights are given as two tracklets,
version zero grades each one alone: ITF and REJECT.) But the grade exists already, so please
prepare for it in code that uses this package.

## What comes next

The two rules will be replaced by statistical rules, one at a time:

1. **ITF:** how likely is it that the detections of a tracklet belong to one object?
2. **IOD:** how likely is it that all the tracklets of a group belong to one object?

A new rule is a class with a `name` and a `check` method (see `ItfRule` in `itf.py` and
`IodRule` in `iod.py`). It can be tried without changing anything else:

```python
grade_tracklets(group, itf_rule=MyNewItfRule())
```

## Tests

```bash
uv sync --all-groups --locked
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy association_validation
```
