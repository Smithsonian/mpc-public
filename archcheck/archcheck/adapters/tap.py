"""One shared way to ask a TAP service and read its answer.

TAP (Table Access Protocol) services take an ADQL query and answer with a
VOTable (an XML table format). ADQL is the SQL-like query language of TAP.

The request goes through the adapter's own HTTP client, so it keeps the rate
limit, the retries and the allowed hosts. The answer is then read with pyvo,
the standard Python package for these services. pyvo checks the answer's
``QUERY_STATUS``. Services report a failed query that way, often with HTTP
status 200. This module turns the result into adapter errors:

* ``OVERFLOW`` (the row limit was reached) gives ``ResultTruncated``;
* a message about a database connection gives ``SourceUnavailable``;
* any other error, or an answer that is not a VOTable, gives ``ArchiveAPIError``.

The NSC adapter still asks for CSV, because its recorded test answers are
CSV. A CSV answer has no ``QUERY_STATUS``, so for NSC a full answer is found
by counting rows (the base class does this). An error answer is a VOTable even
when CSV was asked for, so errors still go through pyvo. NSC will move to
VOTable when its answers are recorded again.

It also checks that every expected column is in the answer. A missing column
means the schema changed. Rows are returned as dicts. A missing value is None.
"""

from __future__ import annotations

import csv
import io
import warnings
from typing import Any, Literal

from astropy.io.votable import parse
from pyvo.dal import DALFormatError, DALQueryError
from pyvo.dal.tap import TAPResults

from archcheck.adapters.base import (
    ArchiveAPIError,
    HttpClient,
    ResultTruncated,
    SourceUnavailable,
)

Row = dict[str, Any]
# Words in a failed query's message that mean the service's database is down
# or full, not that the query was wrong. Both were seen live from Data Lab.
UNAVAILABLE_MESSAGES = ("connect to database", "too many clients")


def tap_query(
    http: HttpClient,
    url: str,
    adql: str,
    *,
    columns: tuple[str, ...],
    max_rows: int,
    service: str,
    answer_format: Literal["votable", "csv"] = "votable",
    headers: dict[str, str] | None = None,
) -> list[Row]:
    """Send one ADQL query to a TAP ``sync`` endpoint and return its rows.

    ``service`` is a short name used in error messages, for example "NSC TAP".
    """
    # REQUEST=doQuery is required by TAP 1.0 (Data Lab refuses a query without
    # it) and allowed by TAP 1.1. VOTable is the default answer format.
    params: dict[str, Any] = {
        "REQUEST": "doQuery",
        "LANG": "ADQL",
        "MAXREC": max_rows,
        "QUERY": adql,
    }
    if answer_format == "csv":
        params["FORMAT"] = "csv"
    text = http.request_text("GET", url, params=params, headers=headers)
    if answer_format == "csv" and not text.lstrip().startswith("<"):
        return _csv_rows(text, columns, service)
    results = _results(text, service, url)
    if results.query_status.upper() == "OVERFLOW":
        raise ResultTruncated(f"{service} reported OVERFLOW")
    table = results.to_table()
    missing = [c for c in columns if c not in table.colnames]
    if missing:
        raise ArchiveAPIError(
            f"{service} answer lacks {missing}; the schema may have changed"
        )
    values = [table[c].tolist() for c in columns]  # a masked value becomes None
    return [dict(zip(columns, row, strict=True)) for row in zip(*values, strict=True)]


def _csv_rows(text: str, columns: tuple[str, ...], service: str) -> list[Row]:
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in columns if c not in (reader.fieldnames or [])]
    if missing:
        raise ArchiveAPIError(
            f"{service} answer lacks {missing}; the schema may have changed"
        )
    # An empty cell is a missing value.
    return [{c: (row[c] if row[c] != "" else None) for c in columns} for row in reader]


def _results(text: str, service: str, url: str) -> TAPResults:
    if not text.lstrip().startswith("<"):
        raise ArchiveAPIError(f"{service} answer is not a VOTable: {text[:120]!r}")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # VOWarning, and pyvo's OVERFLOW warning
            return TAPResults(parse(io.BytesIO(text.encode())), url=url)
    except DALQueryError as exc:
        message = str(exc.reason or "")
        if any(m in message.lower() for m in UNAVAILABLE_MESSAGES):
            raise SourceUnavailable(f"{service}: {message}") from exc
        raise ArchiveAPIError(f"{service} query failed: {message}") from exc
    except DALFormatError as exc:
        raise ArchiveAPIError(f"{service} answer holds no results table") from exc
    except Exception as exc:  # astropy raises several types for bad XML
        raise ArchiveAPIError(
            f"{service} answered with markup that is not a VOTable: {text[:120]!r}"
        ) from exc
