# How archival observations are validated

!!! info "Work in progress"
    This page describes the validation chain that the Minor Planet Center (MPC)
    is building for archival submissions. Most of it is not built yet. None of
    it is used to accept or reject observations yet. The
    [status table](#what-is-built-today) says which parts exist. The plan may
    change as the work goes on.

An archival submission reports detections that someone measured in images
from a public archive. Many of these submissions are now made with AI tools,
and some hold thousands of detections. The MPC cannot review them all by hand.
So the MPC is building tools that check them automatically.

A detection is one reported position (RA and Dec) of an object at one time,
from one observatory code (obscode). Each detection must pass three stages
before the MPC accepts it.

## The three stages

```mermaid
flowchart TD
    IN["Archival submission<br/>detections: obscode, UTC mid-time, RA/Dec"] --> S1

    subgraph S1 ["Stage 1: Are the detections real, and are they of moving objects?"]
        direction TB
        S1a["Is there a real source at each reported time and position<br/>in the archive the detection claims to come from?"]
        S1b["Is the source moving, and not a star or a galaxy?"]
        S1a --> S1b
    end

    S1 -- "no" --> R1(["Not accepted"])
    S1 -- "yes" --> S2

    subgraph S2 ["Stage 2: Attribution. Are the detections of known objects?"]
        S2a["Compare each tracklet with the predicted positions<br/>of objects that already have orbits"]
    end

    S2 -- "known object" --> K(["Attributed to that object"])
    S2 -- "unknown object" --> S3

    subgraph S3 ["Stage 3: Linkage. Do the detections of an unknown object belong together?"]
        S3a["Are there enough detections, on enough nights,<br/>in a good enough pattern?"]
    end

    S3 -- "enough for an orbit" --> IOD(["IOD: initial orbit determination.<br/>A new object, if an orbit fits all the detections"])
    S3 -- "not enough for an orbit,<br/>but worth keeping" --> ITF(["ITF: kept in the Isolated Tracklet File,<br/>to be linked with other detections later"])
    S3 -- "too few detections" --> R3(["REJECT"])
```

### Stage 1: Are the detections real, and are they of moving objects?

This stage looks at each detection by itself. It asks whether the archive
really holds what the submitter says they measured. It does not use an orbit.
A new object has no orbit, so this stage must work in the same way for known
objects and for new ones. It uses only what was reported (the time, the
position and the obscode) and the archive.

Stage 1 has two parts:

- **Is the detection real?** There must be a source at the reported position,
  in an exposure that the archive holds, at the reported time. The reported
  time must be the UTC mid-time of the exposure.
- **Is it a moving object?** The source must not be a star, a galaxy or
  another object that stays in the same place on the sky.

How these questions are answered depends on what the archive offers. See
[Stage 1 in detail](#stage-1-in-detail) below.

### Stage 2: Attribution. Are the detections of known objects?

Detections in archival submissions may be of objects that the MPC already
knows. In this stage, the MPC compares the detections with the positions that
the orbits of known objects predict for the same times. If the detections
agree with the prediction for one object, within its uncertainty, they are
attributed to that object.

An attributed detection adds to the observations of that object. So it must
also fit the object's orbit well, when the orbit is computed again with the new
detections included.

### Stage 3: Linkage. Do the detections of an unknown object belong together?

Some detections do not belong to any known object. They may be a new
discovery. Or they may be detections of several different objects, or noise,
that were wrongly grouped together.

In this stage the MPC asks whether there are enough detections, in a good
enough pattern. For example: how many detections there are, how many nights
they cover, and how long the time between the first and the last detection is
(the arc length). The answer sends the detections to one of three outcomes.

- **IOD (initial orbit determination).** There are enough detections, on
  enough nights, to try to compute an orbit. The MPC accepts the detections as
  a new object only if an orbit fits all of them well. That is, there must be
  a high probability that all the detections are of the same object, and a
  low probability that they were grouped together by chance.
- **ITF (Isolated Tracklet File).** There are not enough detections for an
  orbit yet, but they are worth keeping. They go to the ITF. The MPC checks the
  ITF regularly against new orbits and new detections, so the detections can
  be linked to an object later.
- **REJECT.** There are too few detections to be useful, for example a
  tracklet of only one or two detections that cannot be linked to any others.
  The detections are not accepted.

The MPC's [identification acceptance criteria](../identifications/acceptance-criteria.md)
give the present rules for linking tracklets. The rules that choose between
the three outcomes may change. For example, a statistical test may replace a
simple count of detections.

A large archive holds a very large number of detections. So by chance, some
detections of different objects will seem to fit one orbit. The more
detections a search uses, the more often this happens. This is why Stage 3
needs strict rules.

## Stage 1 in detail

There are two ways to answer the Stage 1 questions. The way depends on what
the archive publishes.

```mermaid
flowchart TD
    D["One detection:<br/>obscode, UTC mid-time, RA/Dec"] --> Q{"What does the archive<br/>for this obscode publish?"}

    Q -- "a public detection catalogue<br/>(for example Rubin)" --> C1

    subgraph CAT ["Path A: Detection catalogue"]
        C1["Look up the detection in the catalogue,<br/>by its ID, or by its time and position"]
        C1 --> C2{"Is it there, at the reported<br/>time and position?"}
    end

    Q -- "only the exposures (images)" --> E1

    subgraph EXP ["Path B: Exposures only"]
        E1{"1. Exposure: is there an exposure in the archive<br/>whose mid-time is the reported time?"}
        E1 -- "yes" --> E2{"2. Coverage: does the exposure's<br/>footprint contain the RA/Dec?"}
        E2 -- "yes" --> E3{"3. Signal: is there a source at the RA/Dec,<br/>with a high enough signal-to-noise ratio?"}
        E3 -- "yes" --> E4{"4. Moving: is the source absent at the same<br/>RA/Dec in an exposure taken at another time?"}
    end

    C2 -- "yes" --> OK(["Stage 1 passed"])
    E4 -- "yes" --> OK
    C2 -- "no" --> FAIL(["Stage 1 failed"])
    E1 -- "no" --> FAIL
    E2 -- "no" --> FAIL
    E3 -- "no" --> FAIL
    E4 -- "no: the source is always there" --> FAIL
```

### Path A: the archive publishes a detection catalogue

Some surveys publish a catalogue of every detection that their own software
found. The Vera C. Rubin Observatory (obscode X05) is an example. A submitter
who uses such a catalogue can quote the ID of each detection. In ADES, the ID
goes in the `obsSubID` field.

Then Stage 1 is a single lookup. The detection must be in the catalogue, at
the reported time and position, within a small tolerance.

One lookup is enough, because the survey has already done the hard work. Its
software checked that the exposure exists and that the position is in it. It
measured the source and kept it only if its signal was strong enough. Rubin
also subtracts an image of the static sky before it searches for sources. So a
source in its detection catalogue is already known to be something that
changed, and not a star or a galaxy.

A catalogue of every source in single images, without that subtraction, is
different. It answers the question "is the detection real?", but not the
question "is it a moving object?". For such a catalogue, step 4 of Path B is
still needed.

### Path B: the archive holds only exposures

Many archives hold only the exposures (the images) and a description of each
one: when it was taken and which area of sky it covers. Nobody has listed the
sources in them. Then the MPC must check each fact itself, in four steps.

1. **Exposure.** Is there an exposure in the archive, from this obscode, at
   the reported date and time? The reported time must match the UTC mid-time
   of the exposure. A common mistake is to report the start of the exposure.
   That is rejected, and the message says so.
2. **Coverage.** Does the footprint of that exposure contain the reported
   RA/Dec? The footprint is the area of sky that the exposure covers. Where
   the archive gives it, the footprint of each CCD (detector) is used. Then a
   position in a gap between CCDs is not counted as covered.
3. **Signal.** Is there a real source at that RA/Dec? The MPC takes a small
   cutout of the image around the position and measures the signal there. The
   signal-to-noise ratio must be high enough to show that the source is real
   and not noise.
4. **Moving.** Is the source absent at that RA/Dec in an exposure taken at a
   different time? A star or a galaxy is always at the same position. A moving
   object has gone somewhere else. So if the source is absent in the other
   exposure, it is a moving object.

Step 4 needs care. A slow object, for example a distant object beyond Neptune,
can stay at almost the same position for hours or days. So the other exposure
must be taken long enough before or after the detection. If no such exposure
exists, step 4 cannot decide.

### Why Path B needs more steps than Path A

A detection catalogue is evidence of a measured source. An exposure is
evidence only that a picture was taken.

If an exposure exists at the reported time, and covers the reported position,
this does not show that anything was detected there. Anyone can choose a real
exposure and report a position inside it. So the MPC must also check that
there is a real source at that position (step 3), and that the source is
moving (step 4).

In Path A, the survey's own software has already made these checks, for every
detection in its catalogue. The MPC only needs to confirm that the reported
detection is one of them.

### Which archive is asked

Each obscode has one official archive. The official archive is the primary
archive that holds the survey's or the telescope's data. Only the official
archive can show that a detection is not real. Copies and indexes made from it
can only confirm a detection, while the official archive cannot be asked. If
the official archive cannot be asked at all, the result waits, and the check
is tried again later. An archive outage never rejects a detection.

## What is built today

| Part | Status |
| --- | --- |
| Stage 1, Path A: lookup in a detection catalogue | Built for Rubin (lookup by `obsSubID`). In testing. |
| Stage 1, Path B, step 1: exposure at the reported mid-time | Built for some archives. In testing. |
| Stage 1, Path B, step 2: footprint contains the position | Built for some archives. In testing. |
| Stage 1, Path B, step 3: signal at the position | Planned. Some early experiments. |
| Stage 1, Path B, step 4: source absent at another time | Planned. |
| Stage 2: attribution to known objects | Planned. |
| Stage 3: linkage of unknown objects | Planned. |

"In testing" means that the code exists and is being checked against the live
archives. It is not yet used to accept or reject observations.

The Stage 1 code is a Python package called `archcheck`, in the
[mpc-public repository](https://github.com/Smithsonian/mpc-public). It is
public, so that submitters can see how their data are checked, and can
contribute code for more archives.
