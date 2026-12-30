# association-validation

When the Minor Planet Center (MPC) receives detections that do not belong to any known
object, it must decide what to do with them. This package makes that decision. You give it a
whole set of detections that may be one object, on one night or on several nights. It gives:

- one **grade** for the set;
- the detections to **keep**, in groups;
- the detections to **reject**.

| Grade | Meaning |
|---|---|
| **IOD** | The whole set is worth an initial orbit determination: try to compute an orbit |
| **ITF** | No orbit determination now, but all of it is worth keeping in the Isolated Tracklet File |
| **ITF_WITH_PARTIAL_REJECTION** | Some detections are worth keeping in the ITF, and the others are rejected |
| **REJECT** | Nothing is worth keeping |

**Status: version zero (0.0.1.dev0).** The MPC does not use this package yet. Version zero
only counts detections and nights. It does not check whether the detections really belong to
one object. A statistical method is planned (see [What comes next](#what-comes-next)).

This is stage 3 (linkage) of
[how archival observations are validated](https://docs.minorplanetcenter.net/mpc-ops-docs/archival-submissions/how-archival-observations-are-validated/).

## How the decision is made

```mermaid
flowchart TD
    S["A set of detections:<br/>one tracklet for each night"] --> F{"Was an IOD tried,<br/>and did it fail?"}
    F -- no --> Q1{"IOD rule: is the whole set<br/>worth an IOD?"}
    Q1 -- yes --> IOD(["IOD: keep everything<br/>as one group"])
    Q1 -- no --> W["ITF rule: judge<br/>the whole set"]
    F -- yes --> N["ITF rule: judge<br/>each tracklet alone"]
    W --> R(["ITF, ITF_WITH_PARTIAL_REJECTION<br/>or REJECT"])
    N --> R
```

**If the IOD failed**, the detections probably do not all belong to one object. We do not know
which ones are wrong. So the set is split, and each tracklet must be good enough alone.

**If no IOD was tried**, there is nothing against the set, so the ITF rule sees all of it. A
future rule can then keep detections of different nights together.

## The rules of version zero

**Is the set worth an IOD?** (`IodCountRule`) Yes, if the whole set has:

- 6 or more detections;
- on 3 or more nights;
- with an arc of 1 day or more, from the first detection to the last.

A night is a UTC date. A tracklet counts on the date of its first detection. A tracklet with
only one detection does not add a night.

**What is worth keeping in the ITF?** (`ItfCountRule`) Each tracklet with 3 or more
detections. The other tracklets are rejected. This rule looks at each tracklet alone, so it
never keeps two nights together as one group.

A tracklet that is in the ITF already is never rejected.

Some examples. "3 + 2" means 3 detections on one night, and 2 on another night:

| Set | Grade | Keep |
|---|---|---|
| 2 + 2 + 2 | IOD | all |
| 2 + 2 + 2, the IOD failed | REJECT | nothing |
| 3 + 2 + 2, the IOD failed | ITF_WITH_PARTIAL_REJECTION | the 3 |
| 3 + 2 | ITF_WITH_PARTIAL_REJECTION | the 3 |
| 4 + 1 | ITF_WITH_PARTIAL_REJECTION | the 4 |
| 3 + 3 | ITF | all, as two groups |
| 2 + 2 | REJECT | nothing |

IOD means only that an orbit fit is worth trying. The MPC's
[acceptance criteria](https://docs.minorplanetcenter.net/mpc-ops-docs/identifications/acceptance-criteria/)
say what the fitted orbit needs before the MPC accepts it.

## Example

```python
from datetime import datetime

from association_validation import Detection, grade_set, split_into_nights

times = [datetime(2028, 1, 23, 10, m) for m in (0, 20, 40)]
times += [datetime(2028, 1, 24, 10, m) for m in (0, 20)]

tracklets = split_into_nights(Detection(t) for t in times)
result = grade_set(tracklets)

print(result.grade)  # itf_with_partial_rejection
print(result.kept)  # ({'1': (0, 1, 2)},)
print(result.rejected)  # {'2': (0, 1)}
print(result.reason)  # a tracklet needs at least 3 detections; 1 has 3, 2 has 2
```

`kept` and `rejected` give each tracklet's ID, and the positions of the detections in that
tracklet (the first is 0). If you have tracklets already, give them directly:
`grade_set({"trk_a": [...], "trk_b": [...]})`.

If you tried an orbit fit, and it gave no acceptable orbit, ask again:

```python
grade_set(tracklets, iod_failed=True, already_in_itf=already_in_itf)
```

`already_in_itf` has the IDs of the tracklets that are in the ITF now. Give it each time that you
ask. If you forget it, these tracklets can be rejected.

## What this package does not do

It does not fit orbits, and it does not decide if a fit is good. It does not store anything.
For example, it can say "keep these two nights together", but the user of the package decides
how to store them.

## What comes next

The two rules will be replaced by statistical rules, one at a time:

1. **ITF:** which detections are likely to belong to one object? Such a rule could keep "3 + 2"
   together, or reject one bad detection in a good tracklet.
2. **IOD:** how likely is it that all the detections of a set belong to one object?

After a failed IOD, a future version could also try parts of the set (for example, "3 + 2" from
"3 + 2 + 2"), and not only single nights.

A new rule is a class with a `name` and a `check` method (see `ItfRule` in `itf.py` and
`IodRule` in `iod.py`). It can be tried without changing anything else:

```python
grade_set(tracklets, itf_rule=MyNewItfRule())
```

## Tests

```bash
uv sync --all-groups --locked
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy association_validation
```
