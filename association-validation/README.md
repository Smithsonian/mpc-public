# association-validation

When the Minor Planet Center (MPC) receives detections that do not belong to any known
object, it must decide what to do with them. This package makes that decision. You give it a
whole set of detections that may be one object, on one night or on several nights. It gives:

- one **grade** for the set;
- the detections to send for an **IOD** (initial orbit determination), in groups;
- the detections to **keep** in the ITF (Isolated Tracklet File), in groups;
- the detections to **reject**.

| Grade | Meaning |
|---|---|
| **IOD** | The set, or at least one part of it, is worth an IOD: try to compute an orbit. Nothing is rejected |
| **IOD_WITH_PARTIAL_REJECTION** | At least one part of the set is worth an IOD, and some other detections are rejected |
| **ITF** | No IOD now, but all of it is worth keeping in the ITF |
| **ITF_WITH_PARTIAL_REJECTION** | Some detections are worth keeping in the ITF, and the others are rejected |
| **REJECT** | Nothing is worth keeping |

**Status: version 0.1 (0.1.0.dev0).** The MPC does not use this package yet. Version 0.1 looks
only at the times of the detections: how many there are, on how many nights, and how the nights
are spread. It does not check whether the detections really belong to one object. A statistical
method is planned (see [What comes next](#what-comes-next)).

This is stage 3 (linkage) of
[how archival observations are validated](https://docs.minorplanetcenter.net/mpc-ops-docs/archival-submissions/how-archival-observations-are-validated/).

## How the decision is made

```mermaid
flowchart TD
    S["A set of detections:<br/>one tracklet for each night"] --> F{"Did an IOD of<br/>this set fail?"}
    F -- no --> Q1{"IOD rule: is the whole set<br/>worth an IOD?"}
    Q1 -- yes --> IOD(["IOD: the whole set"])
    Q1 -- no --> Q2{"IOD rule: is a smaller<br/>set worth an IOD?"}
    F -- yes --> Q2
    Q2 -- yes --> PART(["IOD: each smaller set<br/>that is good enough"])
    Q2 -- no --> R["ITF rule: judge<br/>what is left"]
    PART -- the rest --> R
    R --> K(["Keep in the ITF,<br/>or reject"])
```

An **apparition** is a time when we can see an object from the Earth. A new apparition starts
after a gap of more than 237 days between two nights.

**The smaller sets.** If a set is not worth an IOD, we make it smaller and test it again:

1. If it starts or ends with single detections, remove them. For example, 2 + 2 + 2 + 1 becomes
   2 + 2 + 2. A single detection in the middle stays.
2. If it does not, and it has more than one apparition, test each apparition alone. A single
   detection between two apparitions is in neither of them.

The ITF rule judges the detections that we remove. In version 0.1, it rejects single detections.

**If an IOD fails**, ask again with `iod_failed=True`, and give only the tracklets of the group
that failed. Each time, the sets are smaller:

1. the whole set;
2. each apparition alone;
3. each night alone. There is no IOD for one night, so the ITF rule judges it.

**What the ITF rule sees.** If no IOD was tried, there is nothing against the set, so the ITF
rule sees all that is left as one set. A future rule can then keep detections of different nights
together. If an IOD failed, the detections probably do not all belong to one object, and we do
not know which ones are wrong. So each tracklet must be good enough alone.

## The rules of version 0.1

**Is a set worth an IOD?** (`IodPatternRule`) Yes, if all of these are true:

| Limit | Where it comes from |
|---|---|
| 6 or more detections, on 3 or more nights | version zero (the MPC acceptance criteria also ask for 3 nights) |
| An arc of 1.6 days or more, from the first detection to the last | MPC identification pipeline |
| If there are only 3 nights: an arc of 15 days or less | MPC acceptance criteria, MPC identification pipeline, and Rubin's checker |
| The first tracklet and the last tracklet have 2 or more detections | MPC identification pipeline |
| Enough nights in the apparitions (see below) | MPC acceptance criteria, and MPC identification pipeline |

If the set has more than one apparition, it needs:

| Apparitions | Nights |
|---|---|
| 2 | 3 or more in one, and 2 or more in the other |
| 3 or 4 | 3 or more in one of them |
| 5 or more | 3 or more in one of them, or 2 or more in two of them |

**What is a night?** Put the times in order. A gap of more than 0.6 days starts a new night. The
MPC splits the tracklets that it receives at the same gap. Midnight does not matter, and
detections from all observatories are counted together. So if observatories around the world
follow an object with no gap of more than 0.6 days, this is one night, also after several days.

**Single detections** can be in the middle of a set, and then they are part of the IOD. But they do
not help the set to pass: they add no night, they do not make the arc longer, and they do not change
where an apparition starts or ends.

**What is worth keeping in the ITF?** (`ItfCountRule`) Each tracklet with 3 or more
detections. The other tracklets are rejected. This rule looks at each tracklet alone, so it
never keeps two nights together as one group. It is the same as in version zero.

A tracklet that is in the ITF already is never rejected.

Some examples. "3 + 2" means 3 detections on one night, and 2 on another night. The nights are
one after the other, if the table does not say something else:

| Set | IOD | Keep in the ITF | Reject |
|---|---|---|---|
| 2 + 2 + 2 | all | | |
| 2 + 2 + 2, the IOD failed | | | all |
| 3 + 2 + 2, the IOD failed | | the 3 | 2 + 2 |
| 2 + 2 + 2, on days 0, 10 and 20 | | | all |
| 2 + 2 + 2, and a 2 one year later | 2 + 2 + 2 | | the last 2 |
| 2 + 2 + 2 + 1 | 2 + 2 + 2 | | the 1 |
| 2 + 2 + 1 | | | all |
| 3 + 2 | | the 3 | the 2 |
| 4 + 1 | | the 4 | the 1 |
| 3 + 3 | | all, as two groups | |

IOD means only that an orbit fit is worth trying. It does not mean that the MPC accepts the
orbit.

### Where the limits come from

- **MPC acceptance criteria:** the rules for
  [ITF-to-ITF submissions](https://docs.minorplanetcenter.net/mpc-ops-docs/identifications/acceptance-criteria/).
- **MPC identification pipeline:** the MPC's program that checks submitted links. Its code is not
  public.
- **Rubin's checker:** [Rubin Observatory's rules](https://github.com/lsst-ssp/sarc-guidance/blob/main/RULES.md)
  for links between its own detections.

We use only the limits that need nothing but times. The other rules need an orbit (for example
the size of the residuals), or positions, so they are not in this package.

Our limits are not always the same as the published ones:

| Limit | This package | MPC acceptance criteria | Rubin's checker |
|---|---|---|---|
| Shortest arc | 1.6 days | 3 days | 3 days |
| Single detections at the ends | not at the start, and not at the end | not at both ends of the same set | not at both ends of the same set |

- **The arc:** 3 days would refuse an object that was seen on three nights in a row.
- **The ends:** we are stricter, because sets that start or end with a single detection have often
  been wrong.

The MPC identification pipeline also has two exceptions that this package does not have:

- It does not use the limits for the arc and the ends if a link has objects from the NEOCP (Near-Earth
  Object Confirmation Page).
- It does not use the rule for apparitions if the orbit shows a distant object (TNO). We decide before
  there is an orbit, so we cannot know this.

### Version zero

Version zero (`IodCountRule`) asks only for 6 detections, 3 nights and an arc of 1 day. Its nights
are UTC dates: a tracklet counts on the date of its first detection. It never tries smaller sets.
You can still use it:

```python
grade_set(tracklets, iod_rule=IodCountRule())
```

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
print(result.reason)  # says why, in words
```

`to_iod`, `kept` and `rejected` give each tracklet's ID, and the positions of the detections in that
tracklet (the first is 0). If you have tracklets already, give them directly:
`grade_set({"trk_a": [...], "trk_b": [...]})`.

Two grades ask for an IOD, so look at `result.to_iod` and not at the grade. Do one orbit fit for
each group in it. If a fit gives no acceptable orbit, ask again with the tracklets of that group:

```python
for group in result.to_iod:
    part = {trkid: tracklets[trkid] for trkid in group}
    if not fit_is_good(part):  # your own orbit fit
        next_result = grade_set(
            part,
            iod_failed=True,
            already_in_itf=set(part) & set(already_in_itf),
        )
```

`already_in_itf` has the IDs of the tracklets that are in the ITF now. Give it each time that you
ask. If you forget it, these tracklets can be rejected.

Give only the group that you fitted, and use the same rules as before. If the IOD rule says that
the set was never worth an IOD, you get an error, because this is probably the wrong set.

## What this package does not do

It does not fit orbits, and it does not decide if a fit is good. It does not store anything.
It sees only times, so it cannot find duplicates. Before you use it, remove detections that were
reported twice.
For example, it can say "keep these two nights together", but the user of the package decides
how to store them.

## What comes next

The two rules will be replaced by statistical rules, one at a time:

1. **ITF:** which detections are likely to belong to one object? Such a rule could keep "3 + 2"
   together, or reject one bad detection in a good tracklet.
2. **IOD:** how likely is it that all the detections of a set belong to one object?

Two smaller ideas for the simple rules:

- Allow an IOD for a set of many single detections, for example 8 detections on 6 nights in less
  than 30 nights. Rubin Observatory does this for distant objects.
- After a failed IOD, try other parts of the set (for example, "3 + 2" from "3 + 2 + 2"), and
  not only single nights.

A new rule is a class with a `name` and a `check` method (see `ItfRule` in `itf.py` and
`IodRule` in `iod.py`). An IOD rule also says which smaller sets to try. A new rule can be tried
without changing anything else:

```python
grade_set(tracklets, itf_rule=MyNewItfRule())
```

## Tests

```bash
uv sync --all-groups --locked
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy association_validation
```
