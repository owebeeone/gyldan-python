"""Guarded collection views that follow their instance across transactions."""

from collections.abc import Mapping, MutableMapping, MutableSequence, Sequence


class ListView(MutableSequence):
    def __init__(self, obj, name):
        self._object, self._name = obj, name

    def _bound(self, *, writing=False):
        return self._object._state.collection(
            self._object, self._name, "list", writing=writing
        )

    def _values(self, *, writing=False):
        return self._bound(writing=writing)[1]

    def __len__(self):
        return len(self._values())

    def __getitem__(self, index):
        return self._values()[index]

    def __setitem__(self, index, value):
        prop, values = self._bound(writing=True)
        entry = self._object._state._collection_entry
        if isinstance(index, slice):
            replacement = self._candidate(prop, values)
            replacement[index] = [entry(prop, item) for item in value]
            self._replace(prop, values, replacement)
        else:
            values[index] = entry(prop, value)

    def __delitem__(self, index):
        prop, values = self._bound(writing=True)
        replacement = self._candidate(prop, values)
        del replacement[index]
        self._replace(prop, values, replacement)

    def insert(self, index, value):
        prop, values = self._bound(writing=True)
        replacement = self._candidate(prop, values)
        replacement.insert(index, self._object._state._collection_entry(prop, value))
        self._replace(prop, values, replacement)

    def _candidate(self, prop, values):
        if self._object._state.migration_validator(prop) is None:
            return values
        return list(values)

    def _replace(self, prop, values, replacement):
        if replacement is not values:
            self._object._state.validate_list_replacement(prop, values, replacement)
            values[:] = replacement

    def sort(self, *, key=None, reverse=False):
        prop, values = self._bound(writing=True)
        replacement = self._candidate(prop, values)
        replacement.sort(key=key, reverse=reverse)
        self._replace(prop, values, replacement)

    def reverse(self):
        prop, values = self._bound(writing=True)
        replacement = self._candidate(prop, values)
        replacement.reverse()
        self._replace(prop, values, replacement)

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
        prop, values = self._bound(writing=True)
        replacement = self._candidate(prop, values)
        replacement *= count
        self._replace(prop, values, replacement)
        return self

    def __eq__(self, other):
        return isinstance(other, Sequence) and list(self) == list(other)

    def __repr__(self):
        return repr(self._values())


class MapView(MutableMapping):
    def __init__(self, obj, name):
        self._object, self._name = obj, name

    def _bound(self, *, writing=False):
        return self._object._state.collection(
            self._object, self._name, "map", writing=writing
        )

    def _values(self, *, writing=False):
        return self._bound(writing=writing)[1]

    def __len__(self):
        return len(self._values())

    def __iter__(self):
        return iter(self._values())

    def __getitem__(self, key):
        return self._values()[key]

    def __setitem__(self, key, value):
        prop, values = self._bound(writing=True)
        values[key] = self._object._state._collection_entry(prop, value)

    def __delitem__(self, key):
        _, values = self._bound(writing=True)
        key = values._key(key)
        del values[key]
        self._object._state.map_entry_deleted(self._name, key)

    def __eq__(self, other):
        return isinstance(other, Mapping) and self._values() == other

    def __repr__(self):
        return repr(self._values())
