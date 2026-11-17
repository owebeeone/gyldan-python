"""Python mappings with the same tagged-key identity as Query selectors."""

from collections.abc import Mapping, MutableMapping

from gyldan_core import NotAcceptable, NotAllowed, QueryKey


class KeyMap(MutableMapping):
    """Mixed key kinds without Python's True/1/1.0 collision.

    Indexing accepts raw keys or QueryKey. Iteration returns QueryKey, so
    converting this mapping to dict also preserves every key kind. Construct
    colliding input keys with QueryKey or a sequence of pairs, not a raw dict.
    """

    def __init__(self, values=(), *, writable=True, guard=None):
        pairs = values.items() if isinstance(values, Mapping) else values
        self._values = {}
        for key, value in pairs:
            self._values[self._key(key)] = value
        self._writable = writable
        self._guard = guard

    @staticmethod
    def _key(value):
        key = QueryKey(value)
        if key.value is None:
            raise NotAcceptable("no_entry_key")
        return key

    def __getitem__(self, key):
        return self._values[self._key(key)]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def _write(self):
        if not self._writable:
            raise NotAllowed("read_only_collection")
        if self._guard is not None:
            self._guard()

    def __setitem__(self, key, value):
        self._write()
        self._values[self._key(key)] = value

    def __delitem__(self, key):
        self._write()
        del self._values[self._key(key)]

    def __repr__(self):
        return f"KeyMap({self._values!r})"

    def __eq__(self, other):
        if not isinstance(other, Mapping):
            return False
        return self._values == KeyMap(other)._values
