"""Adapter for Rubin Data Preview 2 (DP2): LSSTCam (X05) detections, looked up by ID.

Archive documentation: https://dp2.lsst.io/ and the schema at
                       https://sdm-schemas.lsst.io/dp2.html
Endpoint used:        GET https://data.lsst.cloud/api/tap/sync (TAP, ADQL)
Tables:               dp2.DiaSource, dp2.Source and dp2.Visit
Published rate limit: per account, 1000 TAP requests a minute and 12
                      queries at once (account quota page, 2026-12-09). This
                      adapter sends 1 request a second, one at a time.

This is a detection source (``route = "detection_id"``), like ``rubin_ppdb``.
Rubin's guidance for submitters (https://lsst-ssp.github.io/sarc-guidance/,
version 0.16.0) requires the ID of each detection in the ADES field
``obsSubID``. For DP2 there are two forms:

* ``LSST-DP2-DS-<diaSourceId>``: a detection on a difference image
  (``dp2.DiaSource``);
* ``LSST-DP2-S-<sourceId>``: a detection on a single visit image
  (``dp2.Source``).

One lookup sends up to three queries: one for each table that the IDs name,
and one for the visits of the detections found. ``dp2.Visit`` gives the
exposure time, and also the mid-time for a ``Source``, because ``dp2.Source``
has no time column. The adapter does not join the tables in ADQL. A join would
silently leave out a detection whose visit is missing, and that would reject
the observation. Here a missing visit is an error.

Times: ``DiaSource.midpointMjdTai`` and ``Visit.expMidptMJD`` are the mid-time
of the visit at the centre of the camera, as MJD in TAI. The schema says that
visit times are accurate to 10 ms. They are not corrected for the motion of the
shutter across the camera. Rubin's guidance tells submitters to copy this time,
to the millisecond. So a correct report agrees with it to about 1 ms, and the
registry entry sets a time tolerance of 5 ms (``time_tolerance_s``). This tests
that the time was copied and converted correctly. It does not test Rubin's
clock.

DP2 is a fixed release. An ID that is not in it does not name a DP2 detection.

DP2 is not public. Only people with Rubin data rights can read it, so every
request needs a token: the Rubin Science Platform token, read as the
credential named ``rubin`` (``credential_name``), as for the PPDB. It is sent
only to ``data.lsst.cloud``. This adapter does not use or need the signature
that Rubin's own checker can add to a file.

Not yet checked against the live service (see TODO.md): how long a lookup by
``diaSourceId`` takes. The schema lists an index on ``Source.sourceId``, but
only a unique constraint on ``DiaSource.diaSourceId``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Any, ClassVar

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    Detection,
    Exposure,
    SkyRegion,
    TimeWindow,
)
from archcheck.adapters.tap import tap_query

TAP_URL = "https://data.lsst.cloud/api/tap/sync"
# At most 18 digits, so that every ID fits in the archive's 64-bit integer.
OBS_SUB_ID = re.compile(r"LSST-DP2-(DS|S)-([0-9]{1,18})")
DETECTION_COLUMNS = ("visit", "detector", "ra", "dec", "raErr", "decErr", "band")
VISIT_COLUMNS = ("visit", "expMidptMJD", "expTime")


def product_and_id(obs_sub_id: str) -> tuple[str, int] | None:
    """Return ("DS" or "S", ID number) for a DP2 obsSubID, or None for any other."""
    m = OBS_SUB_ID.fullmatch(obs_sub_id)
    return (m[1], int(m[2])) if m else None


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


class RubinDp2Adapter(ArchiveAdapter):
    """LSSTCam detections in Rubin Data Preview 2 (needs a Rubin token)."""

    name: ClassVar[str] = "rubin_dp2"
    obscodes: ClassVar[frozenset[str]] = frozenset({"X05"})
    time_scale = "TAI"
    time_convention = "MID"
    time_format = "mjd"

    route = "detection_id"
    credential_name: ClassVar[str] = "rubin"  # the same token as the PPDB
    # 200 IDs a query keeps the URL near 4,200 characters.
    max_rows_per_query: ClassVar[int] = 201
    allowed_hosts: ClassVar[frozenset[str]] = frozenset({"data.lsst.cloud"})

    def build_queries(self, ids: Sequence[str]) -> dict[str, str]:
        """Return the ADQL for each product in ``ids`` (public so tests can check it).

        Only the digits of an ID are put in a query. An ID of another form
        cannot be found here, and the core reports it as not found.
        """
        wanted: dict[str, set[int]] = {}
        for found in map(product_and_id, ids):
            if found is not None:
                wanted.setdefault(found[0], set()).add(found[1])
        queries = {}
        for product, numbers in sorted(wanted.items()):
            table, key, columns = _table(product)
            listed = ", ".join(str(n) for n in sorted(numbers))
            queries[product] = (
                f"SELECT {', '.join(columns)} FROM {table} WHERE {key} IN ({listed})"
            )
        return queries

    def _query_ids(self, obscode: str, ids: Sequence[str]) -> list[dict[str, Any]]:
        rows = []
        for product, adql in self.build_queries(ids).items():
            _, key, columns = _table(product)
            units = {"ra": "deg", "dec": "deg"}
            if product == "DS":
                units["midpointMjdTai"] = "d"
            for row in self._ask(adql, columns, units):
                rows.append(row | {"id": row[key], "product": product})
        if any(_missing(r["visit"]) for r in rows):
            raise ArchiveAPIError("a DP2 detection has no visit")
        visits = self._visits({int(r["visit"]) for r in rows})
        for row in rows:
            visit = visits.get(int(row["visit"]))
            if visit is None:
                raise ArchiveAPIError(f"DP2 has no visit {row['visit']}")
            row["expTime"] = visit["expTime"]
            if row["product"] == "S":
                row["midpointMjdTai"] = visit["expMidptMJD"]
        return rows

    def _visits(self, visits: set[int]) -> dict[int, dict[str, Any]]:
        if not visits:
            return {}
        listed = ", ".join(str(v) for v in sorted(visits))
        columns = ", ".join(VISIT_COLUMNS)
        adql = f"SELECT {columns} FROM dp2.Visit WHERE visit IN ({listed})"
        rows = self._ask(adql, VISIT_COLUMNS, {"expMidptMJD": "d", "expTime": "s"})
        if len({r["visit"] for r in rows}) != len(rows):
            raise ArchiveAPIError("DP2 gave two rows for one visit")
        return {int(r["visit"]): r for r in rows}

    def _ask(
        self, adql: str, columns: tuple[str, ...], units: dict[str, str]
    ) -> list[dict[str, Any]]:
        return tap_query(
            self.http,
            TAP_URL,
            adql,
            columns=columns,
            max_rows=self.max_rows_per_query,
            service="DP2 TAP",
            headers={"Authorization": f"Bearer {self.credential()}"},
            units=units,
        )

    def _query(
        self, obscode: str, window: TimeWindow, region: SkyRegion
    ) -> list[dict[str, Any]]:
        raise ArchiveAPIError("DP2 is only asked by detection ID")

    def _exposure(
        self, row: dict[str, Any], obscode: str, region: SkyRegion
    ) -> Exposure:
        source_id = f"LSST-DP2-{row['product']}-{row['id']}"
        needed = [row[c] for c in ("id", "midpointMjdTai", "expTime", "ra", "dec")]
        if any(_missing(v) for v in needed):
            # Never drop a row silently: raise so this source counts as failed.
            raise ArchiveAPIError(
                f"DP2 row has a missing ID, time or position: {source_id}"
            )
        return self.exposure(
            exposure_id=str(row["visit"]),
            ccd=None if _missing(row["detector"]) else str(row["detector"]),
            time_native=repr(float(row["midpointMjdTai"])),
            exptime_s=float(row["expTime"]),
            # A detection is a measured position on one detector.
            coverage=self.point(float(row["ra"]), float(row["dec"]), level="detector"),
            detection=Detection(source_id=source_id, withdrawn=False),
            extra={
                c: (None if _missing(row[c]) else row[c])
                for c in ("band", "raErr", "decErr")
            },
        )


def _table(product: str) -> tuple[str, str, tuple[str, ...]]:
    """The table of a product, its ID column and the columns to ask for."""
    if product == "DS":
        columns = ("diaSourceId", *DETECTION_COLUMNS, "midpointMjdTai")
        return "dp2.DiaSource", "diaSourceId", columns
    return "dp2.Source", "sourceId", ("sourceId", *DETECTION_COLUMNS)
