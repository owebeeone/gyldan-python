"""Object identities, transactions and typed deltas over public Core Py APIs.

Adapted from the probe's ObjectHandle/WrapperHandle/WrapperTransaction design.
Provider internals and native imports stay outside this module.
"""

import weakref
from collections.abc import Mapping

from gyldan_core import (
    ROOT_CONCEPT_ID,
    NotAcceptable,
    NotAllowed,
    NotThere,
    QueryKey,
    StagingIOError,
)
from gyldan_core import (
    PropertyType as T,
)
from gyldan_core import (
    PropertyValue as V,
)
from gyldan_core.migrations import in_migration_callback, reject_migration_reentry

from .collections import ListView, MapView
from .concepts import apply_definition, definition_from_class, is_declaration
from .generation import ClassFacts, class_facts, factory, property_facts, signature
from .keys import KeyMap

_REMOVE = object()
_MANY = {"list", "map", "reference_list", "reference_map"}


class _Object:
    __slots__ = ("__weakref__", "_current", "_state")

    def __init__(self, state):
        self._state = state
        self._current = None


def instance_id(obj):
    if not isinstance(obj, _Object):
        raise NotAcceptable("not_generated_object")
    return obj._state.identity


def current(obj):
    if not isinstance(obj, _Object):
        raise NotAcceptable("not_generated_object")
    if isinstance(obj._state, _CurrentState):
        return obj
    if obj._current is None:
        obj._current = type(obj)(_CurrentState(obj._state))
    return obj._current


def _hierarchy_key(identity, graph, path=()):
    if identity in path:
        raise NotAcceptable("concept_cycle")
    descriptor = graph[identity]
    own = signature(descriptor, property_facts(descriptor, graph))
    return own, tuple(
        _hierarchy_key(p, graph, path + (identity,)) for p in descriptor.parents
    )


def _encode_nonreference(prop, value):
    kind = prop.property_type
    if kind is T.UNKNOWN:
        kind = {str: T.STRING, bool: T.BOOLEAN, int: T.NUMBER, float: T.NUMBER}.get(
            type(value)
        )
        if kind is None:
            raise NotAcceptable("invalid_value")
        if type(value) is int and not -(1 << 63) <= value < (1 << 63):
            kind = T.BIGINT
    try:
        return V(value, kind)
    except NotAcceptable as error:
        if kind is T.NUMBER and type(value) is int:
            raise NotAcceptable(
                "number_overflow", "Use a bigint property for this integer"
            ) from error
        raise

def _encode_field(prop, value, encode_scalar):
    if prop.shape not in _MANY:
        return {QueryKey(None): encode_scalar(prop, value)}
    if prop.shape.endswith("list"):
        if not isinstance(value, (list, tuple, ListView)):
            raise NotAcceptable("invalid_list")
        pairs = enumerate(value)
    else:
        if not isinstance(value, Mapping):
            raise NotAcceptable("invalid_map")
        pairs = value.items()
    result = {}
    for key, item in pairs:
        selector = QueryKey(key)
        if selector.value is None:
            raise NotAcceptable("no_entry_key")
        encoded = encode_scalar(prop, item)
        if encoded is _REMOVE:
            raise NotAcceptable("absent_collection_entry")
        result[selector] = encoded
    return result


class _ClassSpace:
    def __init__(self, scope):
        self._scope = scope
        self._classes = {}

    def _class_from_graph(self, identity, graph):
        if identity not in graph:
            raise NotAllowed("uncommitted_concept")
        descriptor = graph[identity]
        props = property_facts(descriptor, graph)
        key = _hierarchy_key(identity, graph)
        found = self._classes.get(identity)
        if found is not None and found[0] == key:
            return found[1]
        bases = tuple(
            self._class_from_graph(parent, graph) for parent in descriptor.parents
        ) or (_Object,)
        try:
            cls = factory(self._scope, signature(descriptor, props), props)(bases)
        except TypeError as error:
            raise NotAcceptable(
                "invalid_python_inheritance", descriptor.name
            ) from error
        ancestry = frozenset({identity}).union(
            *(class_facts(b).ancestry for b in bases if b is not _Object)
        )
        cls._gyld_facts = ClassFacts(weakref.ref(self), identity, props, ancestry, key)
        self._classes[identity] = key, cls
        return cls


class ObjectHandle(_ClassSpace):
    def __init__(self, handle):
        self._backend = handle
        super().__init__(handle.database_identity())
        self._fixed = handle.is_fixed()
        self._instances = {}
        self._migration_runner = None
        self._transaction = None
        self._stale = False

    def get_version(self):
        return self._backend.get_version()

    def _wrap(self, metadata):
        if not metadata.class_available:
            raise NotAllowed("uncommitted_concept")
        cls = self._class_from_graph(metadata.concept_id, metadata.descriptors)
        key = metadata.instance_id, class_facts(cls).signature
        if key not in self._instances:
            obj = cls(_State(self, metadata.instance_id, class_facts(cls)))
            self._instances[key] = obj
        return self._instances[key]

    def get(self, identity):
        return self._wrap(self._backend.describe_instance(identity))

    def get_concept(self, name):
        return self.get(self._backend.get_concept(name).get_instance_id())

    def _concept(self, concept):
        if isinstance(concept, str):
            return self._backend.get_concept(concept).get_instance_id()
        if (
            not isinstance(concept, _Object)
            or class_facts(type(concept)).concept_id != ROOT_CONCEPT_ID
        ):
            raise NotAcceptable("not_concept")
        if concept._state.owner is not self:
            raise NotAcceptable("foreign_handle")
        return instance_id(concept)

    def get_class(self, concept):
        identity = self._concept(concept)
        return self._class_from_graph(identity, self._backend.schema(identity))

    def _writable(self):
        reject_migration_reentry()
        if self._stale:
            raise NotAllowed("stale_after_io_failure")
        if self._fixed:
            raise NotAllowed("fixed")
        if self._transaction is None or not self._transaction.active:
            raise NotAllowed("no_transaction")
        if self._backend.is_closed():
            raise NotAllowed("handle_closed")
        if self._transaction.failure is not None:
            raise self._transaction.failure
        if self._transaction._rollback_only is not None:
            raise self._transaction._rollback_only

    def create(self, concept, **properties):
        self._writable()
        identity = self._concept(concept)
        cls = self._class_from_graph(identity, self._backend.schema(identity))
        facts = class_facts(cls)
        if any(name not in facts.properties for name in properties):
            raise NotAcceptable("undefined_property")
        name = properties.get("name", "") if identity == ROOT_CONCEPT_ID else ""
        if identity == ROOT_CONCEPT_ID and (type(name) is not str or not name):
            raise NotAcceptable("invalid_concept_name")
        # Validate all values before asking the provider for one atomic builder.
        encoded = []
        for attribute, value in properties.items():
            prop = facts.properties[attribute]
            values = self._encode_field(prop, value)
            encoded.extend(
                (prop.storage_name, key.value, payload)
                for key, payload in values.items()
                if payload is not _REMOVE
            )
        return self._build_instance(identity, name, encoded)

    def _build_instance(self, identity, name, encoded):
        definition = self._backend.get_instance(identity)
        builder = definition.get_concept_builder(name)
        try:
            for storage_name, key, value in encoded:
                builder.set_keyed_property(storage_name, key, value)
            created = builder.build()
        except StagingIOError as error:
            self._transaction._staging_failed(error)
            raise
        result = self.get(created)
        self._transaction.created.append(result)
        return result

    def _encode_scalar(self, prop, value, *, for_query=False):
        if value is None:
            if for_query:
                raise NotAcceptable(
                    "null_query_operand", "Use exists() or missing() instead of None"
                )
            if prop.property_type is T.CONCEPT_INSTANCE:
                return V(None, T.CONCEPT_INSTANCE)
            if prop.property_type is T.NULL:
                return V(None, T.NULL)
            return _REMOVE
        if prop.property_type is T.CONCEPT_INSTANCE:
            if not isinstance(value, _Object):
                raise NotAcceptable("not_generated_reference")
            state = (
                value._state.state
                if isinstance(value._state, _CurrentState)
                else value._state
            )
            if state.invalid:
                raise NotThere("rolled_back_reference")
            target = class_facts(type(value))
            if value._state.owner._scope is not self._scope:
                raise NotAcceptable("foreign_database")
            if for_query and value._state.owner is not self:
                raise NotAcceptable("foreign_handle")
            if (
                prop.target_concept is not None
                and prop.target_concept not in target.ancestry
            ):
                raise NotAcceptable("reference_target_mismatch")
            return V(instance_id(value), T.CONCEPT_INSTANCE)
        return _encode_nonreference(prop, value)

    def _encode_field(self, prop, value):
        return _encode_field(prop, value, self._encode_scalar)

    def transaction(self):
        return Transaction(self)

    def at(self, version):
        view = ObjectHandle(self._backend.at(version))
        view._migration_runner = self._migration_runner
        return view

    def create_handle(self, mode, *, parents=()):
        reject_migration_reentry()
        if not isinstance(parents, (tuple, list)) or any(
            not isinstance(p, ObjectHandle) for p in parents
        ):
            raise NotAcceptable("invalid_parents")
        child = ObjectHandle(
            self._backend.create_handle(
                mode, parents=tuple(p._backend for p in parents)
            )
        )
        child._migration_runner = self._migration_runner
        return child

    def define(self, declaration, *, name=None):
        """Apply a class declaration in the caller's transaction.

        Decorated classes reconcile their concept's own fields. Plain classes
        add or check scalar annotations. An int annotation means bigint.
        """
        self._writable()
        if is_declaration(declaration):
            return apply_definition(self, definition_from_class(declaration, name=name))
        from typing import get_type_hints

        if not isinstance(declaration, type):
            raise NotAcceptable("not_python_class")
        concept_name = name or declaration.__name__
        try:
            concept = self.get_concept(concept_name)
        except NotThere:
            concept = self.create("concept", name=concept_name)
        for field, annotation in get_type_hints(declaration).items():
            kind = {str: T.STRING, int: T.BIGINT, float: T.NUMBER, bool: T.BOOLEAN}.get(
                annotation
            )
            if kind is None:
                raise NotAcceptable("unsupported_annotation", field)
            if field not in concept.properties:
                concept.properties[field] = self.create(
                    "property", name=field, property_type=kind.value, required=False
                )
            elif concept.properties[field].property_type != kind.value:
                raise NotAcceptable("declaration_type_mismatch", field)
        return concept


class _State:
    def __init__(self, owner, identity, facts):
        self.owner, self.identity, self.facts = owner, identity, facts
        self.cache = {}
        self.working = {}
        self.initial = {}
        self.staged = {}
        self.invalid = False
        self.collections = {}

    def _alive(self):
        if self.invalid:
            raise NotThere("rolled_back_instance")
        if self.owner._backend.is_closed():
            raise NotAllowed("storage_closed")

    def _reading(self, name, prop, committed):
        if self.invalid:
            raise NotThere("rolled_back_instance")
        key = name, committed
        result = self.owner._backend.reading(
            self.identity,
            prop.storage_name,
            cached=self.cache.get(key),
            entries=prop.shape in _MANY,
            committed=committed,
        )
        actual = result.metadata.concept_id
        if (
            actual in result.metadata.descriptors
            and _hierarchy_key(actual, result.metadata.descriptors)
            != self.facts.signature
        ):
            raise NotAllowed(
                "definition_changed",
                "Look this instance up again after its definition changes",
            )
        self.cache[key] = result
        return result

    def _reference(self, metadata, *, committed):
        target = self.owner._wrap(metadata)
        return current(target) if committed else target

    def _rebind_reference(self, value):
        if value is not None and (
            value._state.owner is not self.owner
            or isinstance(value._state, _CurrentState)
        ):
            return self.owner.get(instance_id(value))
        return value

    def _collection_entry(self, prop, value):
        if prop.property_type is T.CONCEPT_INSTANCE:
            self.owner._encode_scalar(prop, value)
            return self._rebind_reference(value)
        return value

    def _decode(self, reading, prop, committed):
        if prop.shape in _MANY:
            pairs = []
            for key, value in reading.entries:
                entry = (
                    self._reference(reading.references[key], committed=committed)
                    if key in reading.references
                    else value.value
                )
                pairs.append((key, entry))
            if prop.shape.endswith("list"):
                if any(key.kind != "integer" or key.value < 0 for key, _ in pairs):
                    raise NotAcceptable("invalid_list_index")
                return [value for _, value in sorted(pairs, key=lambda pair: pair[0])]
            return KeyMap(pairs)
        value = (
            reading.value if reading.value is not None else reading.definition.default
        )
        if value is None:
            return None
        if reading.reference is not None:
            return self._reference(reading.reference, committed=committed)
        return value.value

    def _mutable(self):
        tx = self.owner._transaction
        return tx is not None and tx.active and tx.failure is None

    def _value(self, name, *, committed=False):
        prop = next(p for p in self.facts.properties.values() if p.storage_name == name)
        if not committed and name in self.working:
            self._alive()
            value = self.working[name]
        else:
            reading = self._reading(name, prop, committed)
            value = self._decode(reading, prop, committed)
            if (
                not committed
                and not in_migration_callback()
                and self._mutable()
                and prop.shape in _MANY
            ):
                self._touch(name, prop, reading)
                self.working[name] = value
        return value

    def read(self, name, *, committed=False):
        prop = next(p for p in self.facts.properties.values() if p.storage_name == name)
        value = self._value(name, committed=committed)
        if prop.shape in _MANY:
            if self._mutable() and not committed:
                if name not in self.collections:
                    view = ListView if prop.shape.endswith("list") else MapView
                    self.collections[name] = view(self, prop)
                return self.collections[name]
            if prop.shape.endswith("list"):
                return tuple(value)
            return KeyMap(value, writable=False)
        return value

    def _touch(self, name, prop, reading):
        if name not in self.initial:
            baseline = (
                dict(reading.entries)
                if prop.shape in _MANY
                else {
                    QueryKey(None): reading.value
                    if reading.value is not None
                    else _REMOVE
                }
            )
            self.initial[name] = baseline
            self.staged[name] = dict(baseline)
        self.owner._transaction.participants[id(self)] = self

    def set(self, name, value):
        self.owner._writable()
        self._alive()
        prop = next(p for p in self.facts.properties.values() if p.storage_name == name)
        self.owner._encode_field(prop, value)
        is_reference = prop.property_type is T.CONCEPT_INSTANCE
        if prop.shape.endswith("list"):
            value = (
                [self._rebind_reference(item) for item in value]
                if is_reference
                else list(value)
            )
        elif prop.shape.endswith("map"):
            if is_reference:
                value = (
                    (key, self._rebind_reference(item)) for key, item in value.items()
                )
            value = KeyMap(value, guard=self.owner._writable)
        elif is_reference:
            value = self._rebind_reference(value)
        if name not in self.initial:
            self._touch(name, prop, self._reading(name, prop, False))
        self.working[name] = value

    def changes(self):
        result = []
        desired_default = {}
        for prop in self.facts.properties.values():
            name = prop.storage_name
            if name not in self.working:
                continue
            values = self.owner._encode_field(prop, self.working[name])
            if prop.shape.endswith("list"):
                original = self.initial[name]
                if (
                    len(values) == len(original)
                    and values.keys() != original.keys()
                    and all(key.kind == "integer" and key.value >= 0 for key in original)
                    and list(values.values()) == [original[key] for key in sorted(original)]
                ):
                    # Compact list views preserve the stored positions when their
                    # typed values are unchanged, including after a flushed edit.
                    values = original
            if name == "default":
                desired_default = values
            previous = self.staged[name]
            for key in dict.fromkeys((*previous, *values)):
                old, new = previous.get(key, _REMOVE), values.get(key, _REMOVE)
                if old is new or old == new:
                    continue
                result.append((name, key, new))

        if desired_default and any(name == "property_type" for name, _, _ in result):
            key = QueryKey(None)
            old = self.staged["default"].get(key, _REMOVE)
            new = desired_default.get(key, _REMOVE)
            if old is not _REMOVE and new is not _REMOVE:
                # A type revision must go between removing and restoring the default.
                result.append(("default", key, _REMOVE))
                if old == new:
                    result.append(("default", key, new))
        return result

    def clear(self):
        self.working.clear()
        self.initial.clear()
        self.staged.clear()
        self.cache.clear()


class _CurrentState:
    def __init__(self, state):
        self.state = state
        self.owner = state.owner
        self.identity = state.identity

    def read(self, name):
        return self.state.read(name, committed=True)

    def set(self, name, value):
        raise NotAllowed("current_read_only")


class Transaction:
    def __init__(self, owner):
        self.owner = owner
        self.active = False
        self.change_number = None
        self.participants = {}
        self.created = []
        self.failure = None
        self._rollback_only = None

    def __enter__(self):
        reject_migration_reentry()
        if self.owner._transaction is not None or self.active:
            raise NotAllowed("transaction_open")
        if self.owner._fixed or self.owner._stale:
            raise NotAllowed("fixed" if self.owner._fixed else "stale_after_io_failure")
        self.change_number = None
        self.failure = None
        self._rollback_only = None
        self.participants.clear()
        self.created.clear()
        try:
            self.owner._backend.start_transaction()
        except StagingIOError as error:
            # __enter__ has not returned, so Python will never call __exit__.
            # A streamed BEGIN failure must not strand its end notification.
            self._staging_failed(error)
            self._end_failed()
        self.owner._transaction = self
        self.active = True
        return self

    def _flush(self):
        self.owner._writable()
        try:
            self._apply_changes()
        except StagingIOError as error:
            self._staging_failed(error)
            raise

    def _apply_changes(self):
        operations = [
            (state, name, key, value)
            for state in self.participants.values()
            for name, key, value in state.changes()
        ]

        def priority(item):
            _, name, _, value = item
            if name == "default" and value is _REMOVE:
                return 0
            if name == "property_type":
                return 1
            if name == "default":
                return 3
            return 4 if name in {"properties", "extends"} else 2

        # A later edit may be refused. Record each successful provider mutation
        # so a retry or reversion starts from the edits the provider has accepted.
        for state, name, key, value in sorted(operations, key=priority):
            instance = self.owner._backend.get_instance(state.identity)
            if value is _REMOVE:
                if key.value is None:
                    instance.remove_property(name)
                else:
                    instance.remove_keyed_property(name, key)
                state.staged[name].pop(key, None)
            else:
                instance.set_keyed_property(name, key, value)
                state.staged[name][key] = value

    def __exit__(self, exc_type, exc, traceback):
        reject_migration_reentry()
        try:
            if isinstance(exc, StagingIOError):
                self._staging_failed(exc)
            if self.failure is not None:
                self._end_failed()
            if exc is not None:
                self._discard(exc)
                return False
            if self._rollback_only is not None:
                self._discard(self._rollback_only)
                raise self._rollback_only
            try:
                self._flush()
                self.change_number = self.owner._backend.commit()
            except StagingIOError as error:
                self._staging_failed(error)
                self._end_failed()
            except OSError:
                self.owner._stale = True
                raise
            except BaseException as error:
                self._discard(error)
                raise
            else:
                self._clear()
        finally:
            self.active = False
            self.owner._transaction = None
        return False

    def _staging_failed(self, error):
        if self.failure is None:
            self.failure = error
            # Include cold/non-participating objects: their cached readings may
            # refer to an earlier query flush from this same transaction.
            for obj in self.owner._instances.values():
                obj._state.clear()
            for obj in self.created:
                obj._state.invalid = True

    def _end_failed(self):
        # Consult the provider first so closed/forked sessions retain their
        # guard precedence over a saved transaction error.
        if self.owner._backend.is_closed():
            raise NotAllowed("storage_closed")
        try:
            if self.owner._backend.in_transaction():
                self.owner._backend.rollback()
        except BaseException as error:  # noqa: BLE001 -- preserve the original staging cause
            if error is not self.failure:
                self.failure.add_note(
                    f"Transaction cleanup also failed: {type(error).__name__}: {error}"
                )
        raise self.failure

    def _clear(self):
        for state in self.participants.values():
            state.clear()

    def _discard(self, original):
        try:
            if self.owner._backend.in_transaction():
                self.owner._backend.rollback()
        except BaseException as error:  # noqa: BLE001 -- cleanup must preserve the original body/commit exception
            original.add_note(f"Rollback also failed: {type(error).__name__}: {error}")
        finally:
            self._clear()
            for obj in self.created:
                obj._state.invalid = True


from .query import query  # noqa: F401 -- public convenience export retained from the probe
