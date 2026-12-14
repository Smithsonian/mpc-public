"""Adapter for the Rubin Prompt Products Database (PPDB): LSSTCam (X05) detections, looked up by ID.

Archive documentation: https://sdm-schemas.lsst.io/apdb.html (the PPDB has the
                       same tables as the Alert Production Database)
Endpoint used:        GET https://data.lsst.cloud/api/ppdbtap/sync (TAP, ADQL)
Table:                ppdb.DiaSource (one row per detection on a difference image)
Published rate limit: per account, 1000 TAP requests a minute and 12
                      queries at once on the PPDB (account quota page,
                      2026-12-09). This adapter sends 1 request a second, one
                      at a time.

This is a detection source (``lookup = "id"``). It does not search by time
and sky. Rubin submissions quote, for each observation, the ID of the
detection it was measured from, in the ADES field ``obsSubID``. For
detections from Alert Production difference images, the ID has the form
``LSST-AP-DS-<diaSourceId>``. The adapter looks up those IDs. A detection that
it finds answers two questions at once. Its visit shows that the exposure
exists (Part A). The detection itself shows that a source was measured in
that single exposure, at that position (Part B).

The PPDB is not public. Only people with Rubin data rights can read it, so
every request needs a token: the Rubin Science Platform token, which this
adapter reads as the credential named ``rubin`` (``credential_name``). It is sent only to ``data.lsst.cloud``.

What the live service showed on 2026-12-10:

* Only ``diaSourceId`` is indexed. A lookup of 200 IDs with ``IN (...)``
  took 3.5 s, about the same as one ID. A search on time or position would
  scan the whole table.
* In ``ppdb.SSObservation`` (the detections the MPC accepted), every AP-DS
  ``obssubid`` equals ``LSST-AP-DS-`` + ``diaSourceId``. The AP-DS rows there
  run from 2025-05-02 to 2026-07-14 (316,301 rows).
* ``midpointMjdTai`` is the visit mid-time, MJD in TAI. In DP2 it equals the
  visit's ``expMidptMJD`` exactly. It is not corrected for the motion of the
  shutter. ``SSObservation.midpointMjdTai`` is corrected, and the two can
  differ by up to about 0.24 s. The MPC checks reported times against this
  DiaSource value, because it is the time outside submitters can get, and the
  time Rubin's guidance tells them to report. The tolerances for X05 are in
  ``archcheck.config.STATION_TOLERANCES``: 0.1 arcsec, and for now 0.3 s.
  The 0.3 s is TEMPORARY. It lets Rubin's own submissions, which seem to use
  the corrected time, pass too. The aim is 0.1 s against one agreed time. See
  README.md rules 15 and 16.
* ``exposureTime`` was empty for all of 200 detections tried. The adapter then
  gives an exposure time of 0 s. The mid-time is still exact. But a reported
  start or end time is then seen only as a time mismatch, not named as
  START_TIME or END_TIME.
* ``raErr`` is about 0.05 arcsec (median of 200).
* ``timeWithdrawnMjdTai`` is set when Rubin withdraws a detection. Such a
  detection is reported with ``withdrawn = True``. None of the 200 was
  withdrawn.
* The service ignores ``FORMAT=csv`` and always answers with a VOTable.

Other kinds of Rubin ``obsSubID`` (``AP-S``, ``NV-S``, ``RFL-DS``,
``pDP1-DS``, ``pDP2-DS``) have no table here. The registry entry's
``sub_id_pattern`` sends only ``LSST-AP-DS-`` IDs to this adapter.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Exposure,
    Footprint,
    SkyRegion,
    TimeWindow,
)
from archcheck.adapters.tap import tap_query

TAP_URL = "https://data.lsst.cloud/api/ppdbtap/sync"
TABLE = "ppdb.DiaSource"
ID_PREFIX = "LSST-AP-DS-"
COLUMNS = (
    "diaSourceId",
    "visit",
    "detector",
    "midpointMjdTai",
    "exposureTime",
    "ra",
    "dec",
    "raErr",
    "decErr",
    "band",
    "psfFlux",
    "psfFluxErr",
    "timeWithdrawnMjdTai",
)


def dia_source_id(obs_sub_id: str) -> int | None:
    """Return the diaSourceId in an ``LSST-AP-DS-<id>`` obsSubID, or None."""
    if not obs_sub_id.startswith(ID_PREFIX):
        return None
    digits = obs_sub_id[len(ID_PREFIX) :]
    return int(digits) if digits.isdigit() else None


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


class RubinPpdbAdapter(ArchiveAdapter):
    """LSSTCam difference-image detections in the Rubin PPDB (needs a Rubin token)."""

    name: ClassVar[str] = "rubin_ppdb"
    obscodes: ClassVar[frozenset[str]] = frozenset({"X05"})
    time_scale = "TAI"
    time_convention = "MID"
    time_format = "mjd"

    lookup = "id"
    credential_name: ClassVar[str] = "rubin"
    # 200 IDs a query keeps the URL near 4,200 characters.
    max_rows_per_query: ClassVar[int] = 201
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"data.lsst.cloud"})

    def build_query(self, ids: Sequence[str]) -> str:
        """Return the ADQL for one lookup (public so tests can check it).

        Only IDs of the form ``LSST-AP-DS-<digits>`` are put in the query. So
        the query holds only whole numbers. An ID of another form cannot be
        found here, and the core reports it as not found.
        """
        numbers = sorted({n for n in map(dia_source_id, ids) if n is not None})
        listed = ", ".join(str(n) for n in numbers) or "-1"
        return (
            f"SELECT {', '.join(COLUMNS)} FROM {TABLE} WHERE diaSourceId IN ({listed})"
        )

    def _query_ids(self, obscode: str, ids: Sequence[str]) -> list[dict[str, Any]]:
        return tap_query(
            self.http,
            TAP_URL,
            self.build_query(ids),
            columns=COLUMNS,
            max_rows=self.max_rows_per_query,
            service="PPDB TAP",
            headers={"Authorization": f"Bearer {self.credential()}"},
        )

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        raise ArchiveAPIError("the PPDB is only asked by detection ID")

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        ref = f"diaSource {row['diaSourceId']}"
        needed = [
            row[c] for c in ("diaSourceId", "visit", "midpointMjdTai", "ra", "dec")
        ]
        if any(_missing(v) for v in needed):
            # Never drop a row silently: raise so this source counts as failed.
            raise ArchiveAPIError(f"PPDB row has a missing ID, time or position: {ref}")
        exptime = row["exposureTime"]
        return self.exposure(
            exposure_id=str(row["visit"]),
            ccd=None if _missing(row["detector"]) else str(row["detector"]),
            time_native=repr(float(row["midpointMjdTai"])),
            exptime_s=0.0 if _missing(exptime) else float(exptime),
            footprint=Footprint(
                kind="circle",
                center=(float(row["ra"]), float(row["dec"])),
                radius_deg=0.0,
            ),
            # A detection is a measured position on one detector.
            coverage_level="detector",
            source_id=f"{ID_PREFIX}{int(row['diaSourceId'])}",
            withdrawn=not _missing(row["timeWithdrawnMjdTai"]),
            extra={
                c: (None if _missing(row[c]) else row[c])
                for c in ("band", "psfFlux", "psfFluxErr", "raErr", "decErr")
            },
        )
