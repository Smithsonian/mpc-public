"""In-memory cache of successful adapter answers.

Exposure metadata do not change after they are archived. So a positive answer
can be used again. Keys are (adapter, obscode, window, region). A later step
will add a persistent cache, with exposure ID as the key.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Hashable

from archcheck.models import Exposure


class ExposureCache:
    """Small LRU cache. When it is full, it drops the least recently used answer."""

    def __init__(self, maxsize: int = 10_000) -> None:
        """Create an empty cache holding at most ``maxsize`` answers."""
        self._data: OrderedDict[Hashable, list[Exposure]] = OrderedDict()
        self.maxsize = maxsize

    def get(self, key: Hashable) -> list[Exposure] | None:
        """Return a cached answer or None."""
        if key in self._data:
            self._data.move_to_end(key)
            return self._data[key]
        return None

    def put(self, key: Hashable, value: list[Exposure]) -> None:
        """Store an answer."""
        self._data[key] = value
        self._data.move_to_end(key)
        while len(self._data) > self.maxsize:
            self._data.popitem(last=False)
