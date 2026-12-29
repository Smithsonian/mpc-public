"""The query helpers in archcheck.adapters.base that adapters share."""

import pytest

from archcheck.adapters.base import ArchiveAPIError, corners_to_footprint

NAN = float("nan")


@pytest.mark.parametrize(
    "values", [[10, 10, 11, 10, 11, None], [10, 10, 11, 10, 11, NAN]]
)
def test_corners_with_missing_values_are_an_api_error(values):
    with pytest.raises(ArchiveAPIError, match="unusable outline"):
        corners_to_footprint(values)
