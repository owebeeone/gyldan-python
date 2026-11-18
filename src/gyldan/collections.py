"""Guarded collection views that follow their instance across transactions."""

from collections.abc import Mapping, MutableMapping, MutableSequence, Sequence


class ListView(MutableSequence):
    def __init__(self, state, prop):
        self._state, self._prop = state, prop

    def _values(self, *, writing=False):
        if writing:
            self._state.owner._writable()
        return self._state._value(self._prop.storage_name)

    def __len__(self):
        return len(self._values())

    def __getitem__(self, index):
        return self._values()[index]

    def __setitem__(self, index, value):
        values = self._values(writing=True)
        if isinstance(index, slice):
            value = [self._state._collection_entry(self._prop, item) for item in value]
        else:
            value = self._state._collection_entry(self._prop, value)
        values[index] = value

    def __delitem__(self, index):
        del self._values(writing=True)[index]

    def insert(self, index, value):
        values = self._values(writing=True)
        values.insert(index, self._state._collection_entry(self._prop, value))

    def sort(self, *, key=None, reverse=False):
        self._values(writing=True).sort(key=key, reverse=reverse)

    def copy(self):
        return list(self._values())

    def __add__(self, other):
        return self.copy() + other

    def __radd__(self, other):
        return other + self.copy()

    def __mul__(self, count):
        return self.copy() * count

    __rmul__ = __mul__

    def __imul__(self, count):
        values = self._values(writing=True)
        values *= count
        return self

    def __eq__(self, other):
        return isinstance(other, Sequence) and list(self) == list(other)

    def __repr__(self):
        return repr(self._values())


class MapView(MutableMapping):
    def __init__(self, state, prop):
        self._state, self._prop = state, prop

    def _values(self, *, writing=False):
        if writing:
            self._state.owner._writable()
        return self._state._value(self._prop.storage_name)

    def __len__(self):
        return len(self._values())

    def __iter__(self):
        return iter(self._values())

    def __getitem__(self, key):
        return self._values()[key]

    def __setitem__(self, key, value):
        values = self._values(writing=True)
        values[key] = self._state._collection_entry(self._prop, value)

    def __delitem__(self, key):
        del self._values(writing=True)[key]

    def __eq__(self, other):
        return isinstance(other, Mapping) and self._values() == other

    def __repr__(self):
        return repr(self._values())
