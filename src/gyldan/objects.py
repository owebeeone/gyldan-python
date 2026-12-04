"""Object identities, transactions and typed deltas over public Core Py APIs.

Adapted from the probe's ObjectHandle/WrapperHandle/WrapperTransaction design.
Provider internals and native imports stay outside this module.
"""

import weakref
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

from gyldan_core import (
    ROOT_CONCEPT_ID,
    ROOT_PROPERTY_CONCEPT_ID,
    NotAcceptable,
    NotAllowed,
    NotThere,
    QueryKey,
    SchemaChanged,
    StagingIOError,
    TransactionOrigin,
)
from gyldan_core import (
    PropertyType as T,
)
from gyldan_core import (
    PropertyValue as V,
)
from gyldan_core._property_validator import compile_property_validator, validator_value
from gyldan_core.migrations import in_migration_callback, reject_migration_reentry

from .collections import ListView, MapView
from .concepts import _SCALARS, apply_definition, definition_from_class, is_declaration
from .generation import ClassFacts, class_facts, factory, property_facts, signature
from .keys import KeyMap

_REMOVE = object()
_MANY = {"list", "map", "reference_list", "reference_map"}
_OBJECT_INTERNAL = {"_state", "_current"}
_FIXED_READ_ENTRY = ContextVar("gyldan_fixed_read_entry", default=None)
_FIXED_READ_CONTEXT = ContextVar("gyldan_fixed_read_context")


def _reset_read_context(variable, token):
    try:
        variable.reset(token)
    except (ValueError, RuntimeError):
        # A copied context cannot reset a token from its source. Another thread
        # running the copy can also see a token its source has just consumed.
        return False
    return True


class _FixedReadEntry:
    __slots__ = ("admission", "anchor")

    def __init__(self):
        self.admission = None
        self.anchor = None

    def in_entering_context(self):
        # Leave the current entry in place during validation so any reentrant
        # read still sees the inner scope.
        anchor = self.anchor
        if anchor is None or not _reset_read_context(_FIXED_READ_CONTEXT, anchor):
            return False
        self.anchor = _FIXED_READ_CONTEXT.set(None)
        return True


@lru_cache(maxsize=128)
def _assignment_rule(document, property_type):
    return compile_property_validator(document, property_type)


class _Object:
    __slots__ = ("__weakref__", "_current", "_state")

    def __init__(self, state):
        self._state = state
        self._current = None

    def __getattribute__(self, name):
        if name not in _OBJECT_INTERNAL and not name.startswith("__"):
            state = object.__getattribute__(self, "_state")
            if isinstance(state, _State) and (
                name in state.facts.properties or not hasattr(type(self), name)
            ):
                return state.read_attribute(self, name)
        return object.__getattribute__(self, name)

    def __setattr__(self, name, value):
        if name not in _OBJECT_INTERNAL and not name.startswith("__"):
            state = object.__getattribute__(self, "_state")
            if isinstance(state, _State):
                state.set_attribute(self, name, value)
                return
        object.__setattr__(self, name, value)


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
        state = obj._state
        wrapper = type(obj)(_CurrentState(state))
        if state.migration_aware:
            wrapper._state.refresh(wrapper)
        obj._current = wrapper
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
        kind = {str: T.STRING, bytes: T.BYTES, bool: T.BOOLEAN, int: T.NUMBER,
                float: T.NUMBER}.get(type(value))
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


def _is_builtin_scalar(value):
    kind = type(value)
    return (
        kind is str or kind is bytes or kind is int or kind is float or kind is bool or value is None
    )


class _ClassSpace:
    def __init__(self, scope, owns_immutable_schema=None):
        self._scope = scope
        self._classes = {}
        self._owns_immutable_schema = owns_immutable_schema
        self._schema_class = None

    def _cached_class(self, identity, graph):
        entry = self._schema_class
        if entry is not None and entry[0] is graph and entry[1] == identity:
            return entry[2]
        return None

    def _class_from_graph(self, identity, graph):
        cls = self._cached_class(identity, graph)
        if cls is None:
            cls = self._resolve_class(identity, graph)
            if self._owns_immutable_schema is not None and self._owns_immutable_schema(graph):
                self._schema_class = graph, identity, cls
        return cls

    def _resolve_class(self, identity, graph):
        if identity not in graph:
            raise NotAllowed("uncommitted_concept")
        descriptor = graph[identity]
        props = property_facts(descriptor, graph)
        key = _hierarchy_key(identity, graph)
        found = self._classes.get((identity, key))
        if found is not None:
            return found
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
        self._classes[identity, key] = cls
        return cls


class ObjectHandle(_ClassSpace):
    def __init__(self, handle):
        self._backend = handle
        super().__init__(
            handle.database_identity(), getattr(handle, "_owns_immutable_schema", None)
        )
        self._fixed = handle.is_fixed()
        self._instances = {}
        self._live_instances = {}
        self._fixed_point_instances = {}
        self._migration_runner = None
        self._transaction = None
        self._stale = False

    def get_version(self):
        return self._backend.get_version()

    @contextmanager
    def _fixed_read_scope(self):
        """Yield whether ordinary reads can reuse data on this fixed view."""
        entry = _FixedReadEntry()
        outer = _FIXED_READ_ENTRY.set(entry)
        try:
            if (
                self._fixed
                and not self._stale
                and self._transaction is None
                and not in_migration_callback()
            ):
                backend = self._backend
                begin = getattr(backend, "_begin_fixed_read_scope", None)
                if begin is not None and (proof := begin()) is not None:
                    entry.anchor = _FIXED_READ_CONTEXT.set(None)
                    entry.admission = self, backend, proof
            yield entry.admission is not None
        finally:
            # Copies share the entry. Retire it before restoring our context.
            entry.admission = None
            anchor, entry.anchor = entry.anchor, None
            if anchor is not None:
                _reset_read_context(_FIXED_READ_CONTEXT, anchor)
            _reset_read_context(_FIXED_READ_ENTRY, outer)

    def _fixed_read_proof(self):
        entry = _FIXED_READ_ENTRY.get()
        if entry is None or (admission := entry.admission) is None:
            return None
        owner, backend, proof = admission
        if (
            owner is not self
            or in_migration_callback()
            or not entry.in_entering_context()
        ):
            return None
        if self._backend is not backend or self._stale or self._transaction is not None:
            entry.admission = None
            return None
        return proof

    def _sync_transaction(self):
        active = self._transaction
        if self._stale or (active is not None and active.failure is not None):
            return active
        info = self._backend.transaction_info()
        if active is not None and (info is None or active.attempt != info.attempt):
            active._clear()
            active.active = False
            active = None
        if info is not None:
            if active is None:
                active = Transaction(self)
            active._bind(info)
        self._transaction = active
        return active

    def in_transaction(self):
        return self._sync_transaction() is not None

    def commit(self):
        """Commit the active attempt, including conversions staged by reads."""
        reject_migration_reentry()
        transaction = self._sync_transaction()
        if transaction is None:
            raise NotAllowed("no_transaction")
        return transaction._finish(commit=True)

    def rollback(self):
        """Discard the active attempt, including conversions staged by reads."""
        reject_migration_reentry()
        transaction = self._sync_transaction()
        if transaction is None:
            raise NotAllowed("no_transaction")
        transaction._finish(commit=False)

    def _wrap(self, metadata, *, captured=False, cls=None):
        if not metadata.class_available:
            raise NotAllowed("uncommitted_concept")
        found = self._live_instances.get(metadata.instance_id)
        if found is not None and (
            metadata.migration_aware or found._state.migration_aware
        ):
            if not captured:
                found._state.accept_schema(found, metadata)
            return found
        if cls is None:
            cls = self._class_from_graph(metadata.concept_id, metadata.descriptors)
        key = metadata.instance_id, class_facts(cls).signature
        if key not in self._instances:
            obj = cls(_State(self, class_facts(cls), metadata))
            self._instances[key] = obj
        obj = self._instances[key]
        self._live_instances[metadata.instance_id] = obj
        return obj

    def get(self, identity):
        proof = (
            self._fixed_read_proof() if self._fixed and type(identity) is str else None
        )
        if proof is not None:
            found = self._fixed_point_instances.get(identity)
            if found is not None:
                proof.check_open()
                return found
        backend = self._backend
        metadata = self._read_from_provider(
            backend.describe_instance, identity, _fixed_read_backend=backend
        )
        if metadata.migration_aware:
            self._read_from_provider(self._backend.get_instance, identity)
        found = self._wrap(metadata)
        # Only a successful point lookup can certify this key. The wrapper
        # registry also includes instances first observed by queries or links.
        if (
            proof is not None
            and identity == metadata.instance_id
            and not metadata.migration_aware
            and not found._state.migration_aware
        ):
            self._fixed_point_instances[identity] = found
        return found

    def _read_from_provider(self, operation, *args, _fixed_read_backend=None, **kwargs):
        try:
            result = operation(*args, **kwargs)
        except StagingIOError as error:
            transaction = self._sync_transaction()
            if transaction is not None:
                transaction._staging_failed(error)
            raise
        proof = (
            self._fixed_read_proof()
            if self._fixed and _fixed_read_backend is self._backend
            else None
        )
        if proof is None:
            self._sync_transaction()
        else:
            proof.check_open()
        return result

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
        transaction = self._sync_transaction()
        if transaction is None:
            raise NotAllowed("no_transaction")
        if self._backend.is_closed():
            raise NotAllowed("handle_closed")
        if transaction.failure is not None:
            raise transaction.failure
        if transaction._rollback_only is not None:
            raise transaction._rollback_only
        if transaction._info.rollback_only:
            raise NotAllowed("rollback_only")
        return transaction

    def create(self, concept, **properties):
        transaction = self._writable()
        identity = self._concept(concept)
        if (
            identity not in (ROOT_CONCEPT_ID, ROOT_PROPERTY_CONCEPT_ID)
            and transaction.origin is TransactionOrigin.EXPLICIT_USER
            and all(_is_builtin_scalar(value) for value in properties.values())
        ):
            result = self._try_typed_create(transaction, identity, properties)
            if result is not None:
                return result
        cls = self._class_from_graph(identity, self._backend.schema(identity))
        facts = class_facts(cls)
        if any(name not in facts.properties for name in properties):
            raise NotAcceptable("undefined_property")
        name = properties.get("name", "") if identity == ROOT_CONCEPT_ID else ""
        if identity == ROOT_CONCEPT_ID and (type(name) is not str or not name):
            raise NotAcceptable("invalid_concept_name")
        return self._build_instance(
            identity, name, self._encode_initial(facts, properties),
        )

    def _encode_initial(self, facts, properties):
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
        return encoded

    def _try_typed_create(self, transaction, identity, properties):
        info = transaction._info
        retained = transaction._typed_create
        if retained is None:
            if info.logical_revision != 0:
                return None
            prepare = getattr(self._backend, "_prepare_typed_create", None)
            if prepare is None or (plan := prepare(identity, info.attempt)) is None:
                return None
            cls = self._class_from_graph(identity, plan.descriptors)
            transaction._typed_create = self._backend, identity, plan, cls
        else:
            backend, concept_id, plan, cls = retained
            if self._backend is not backend or identity != concept_id:
                return None
        facts = class_facts(cls)
        if any(name not in facts.properties for name in properties):
            return None
        try:
            encoded = self._encode_initial(facts, properties)
        except NotAcceptable:
            # Resolve the ordinary schema before exposing any validation error.
            return None
        try:
            created = plan.stage(info.logical_revision, encoded)
        except StagingIOError as error:
            transaction._staging_failed(error)
            raise
        if created is None:
            transaction._typed_create = None
            return None

        # Once native creation succeeds, a missing or overtaken receipt still
        # names the record to finish. Only the pre-create miss can start over.
        identity, metadata = created
        if metadata is not None:
            active = self._sync_transaction()
            receipt = metadata.query_view
            if (
                active is transaction and active.attempt == receipt.transaction_uuid
                and active._info.base == receipt.version
                and active._info.logical_revision == receipt.revision
                and not active._info.rollback_only
            ):
                return self._finish_created(identity, metadata=metadata, cls=cls)
        transaction._typed_create = None
        return self._finish_created(identity)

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
        return self._finish_created(created)

    def _finish_created(self, created, *, metadata=None, cls=None):
        result = self.get(created) if metadata is None else self._wrap(metadata, cls=cls)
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

    def ancestor(self, id=None, *, path=None):
        view = ObjectHandle(self._backend.ancestor(id, path=path))
        view._migration_runner = self._migration_runner
        return view

    def branches(self):
        return self.get_version().branches()

    def get_parent_ids(self):
        return self._backend.get_parent_ids()

    def create_handle(self, mode=None, *, links=None, parents=(), bplus_node_size=14,
                      radix_node_size=32):
        reject_migration_reentry()
        layout = dict(bplus_node_size=bplus_node_size, radix_node_size=radix_node_size)
        if links is not None:
            if (mode is not None or parents or not isinstance(links, (tuple, list))
                    or not links or any(not isinstance(link, (tuple, list)) or len(link) != 2
                                        or not isinstance(link[0], ObjectHandle) for link in links)):
                raise NotAcceptable("invalid_parents")
            backend = self._backend.create_handle(
                links=tuple((parent._backend, link_mode) for parent, link_mode in links), **layout
            )
        else:
            if not isinstance(parents, (tuple, list)) or any(
                not isinstance(parent, ObjectHandle) for parent in parents
            ):
                raise NotAcceptable("invalid_parents")
            backend = self._backend.create_handle(
                mode, parents=tuple(parent._backend for parent in parents), **layout
            )
        child = ObjectHandle(backend)
        child._migration_runner = self._migration_runner
        return child

    def merge(self, *, parent=None):
        reject_migration_reentry()
        if parent is not None and not isinstance(parent, ObjectHandle):
            raise NotAcceptable("invalid_merge_parent")
        return self._backend.merge(parent=None if parent is None else parent._backend)

    def merge_to_parent(self, keys, *, parent=None):
        reject_migration_reentry()
        if parent is not None and not isinstance(parent, ObjectHandle):
            raise NotAcceptable("invalid_merge_parent")
        return self._backend.merge_to_parent(keys, parent=None if parent is None else parent._backend)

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
            kind = _SCALARS.get(annotation)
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
    committed = False

    def __init__(self, owner, facts, metadata):
        self.owner, self.identity, self.facts = owner, metadata.instance_id, facts
        self.migration_aware = metadata.migration_aware
        self._effective_migration = metadata.migration_aware
        self.bindings = self._bindings(metadata)
        self.schema_view = metadata.class_schema_view
        self.cache = {}
        self._fixed_readings = None
        self.working = {}
        self.initial = {}
        self.staged = {}
        self.map_deletions = {}
        self.invalid = False
        self.collections = {}

    @staticmethod
    def _bindings(metadata):
        return {
            prop.name: prop
            for prop in metadata.descriptors[metadata.concept_id].properties
        }

    def _describe(self):
        backend = self.owner._backend
        if self.committed:
            backend = backend.snapshot(committed=True)
        return backend.describe_instance(self.identity)

    def _prospective_class(self, obj, metadata):
        if not metadata.class_available:
            raise NotAllowed("uncommitted_concept")
        if metadata.concept_id != self.facts.concept_id:
            raise SchemaChanged("schema_changed")
        graph = metadata.descriptors
        cached = self.owner._cached_class(metadata.concept_id, graph)
        key = (
            class_facts(cached).signature
            if cached is not None
            else _hierarchy_key(metadata.concept_id, graph)
        )
        if key == self.facts.signature:
            return type(obj)
        canonical = (
            self.committed or self.owner._live_instances.get(self.identity) is obj
        )
        if not canonical or not (self.migration_aware or metadata.migration_aware):
            raise NotAllowed("definition_changed")
        return self.owner._class_from_graph(metadata.concept_id, graph)

    def accept_schema(self, obj, metadata):
        cls = self._prospective_class(obj, metadata)
        bindings = self._bindings(metadata)
        if (
            cls is not type(obj)
            or bindings != self.bindings
            or metadata.migration_aware != self._effective_migration
            or (
                metadata.migration_aware
                and metadata.class_schema_view != self.schema_view
            )
        ):
            old_fields = {
                prop.storage_name: prop for prop in self.facts.properties.values()
            }
            facts = class_facts(cls)
            new_fields = {prop.storage_name: prop for prop in facts.properties.values()}
            discarded = []
            unflushed = {name for name, _, _, _ in self.changes()}
            for name in self.working:
                prior = old_fields[name]
                updated = new_fields.get(name)
                if name not in unflushed:
                    discarded.append(name)
                    continue
                if (
                    updated is not None
                    and self.bindings[name].identity == bindings[name].identity
                    and (prior.shape, prior.property_type, prior.target_concept)
                    == (updated.shape, updated.property_type, updated.target_concept)
                ):
                    continue
                raise SchemaChanged("schema_changed")
            object.__setattr__(obj, "__class__", cls)
            self.facts, self.bindings = facts, bindings
            self.cache.clear()
            self._fixed_readings = None
            for name in discarded:
                self.working.pop(name)
                self.initial.pop(name)
                self.staged.pop(name)
                self.map_deletions.pop(name, None)
        self.schema_view = metadata.class_schema_view
        self._effective_migration = metadata.migration_aware
        self.migration_aware |= metadata.migration_aware

    def refresh(self, obj):
        metadata = self._describe()
        self.accept_schema(obj, metadata)
        return metadata

    def _alive(self):
        if self.invalid:
            raise NotThere("rolled_back_instance")
        if self.owner._backend.is_closed():
            raise NotAllowed("storage_closed")

    def _reading(self, prop):
        if self.invalid:
            raise NotThere("rolled_back_instance")
        owner, name = self.owner, prop.storage_name
        cached = self.cache.get(name)
        if (
            cached is not None
            and owner._fixed
            and prop.shape == "scalar"
            and not self.committed
        ):
            retained = self._fixed_readings
            if retained is None or retained.get(name) is not cached:
                # An ordinary native token match could return the supplied
                # reading. Submit only hints previously retained by this state.
                cached = None
            elif (
                _FIXED_READ_ENTRY.get() is not None
                and not self.migration_aware
                and not self.working
            ):
                proof = owner._fixed_read_proof()
                if proof is not None:
                    reading = proof.cached_reading(cached, self.identity, name)
                    if reading is not None:
                        return reading
        order = {"entry_order": "insertion"} if prop.shape.endswith("map") else {}
        return owner._read_from_provider(
            owner._backend.reading,
            self.identity,
            name,
            cached=cached,
            entries=prop.shape in _MANY,
            committed=self.committed,
            **order,
        )

    def _reference(self, metadata, *, committed):
        target = self.owner._wrap(metadata, captured=True)
        return current(target) if committed else target

    def _rebind_reference(self, value):
        if value is not None and (
            value._state.owner is not self.owner
            or isinstance(value._state, _CurrentState)
        ):
            return self.owner.get(instance_id(value))
        return value

    def _collection_entry(self, prop, value):
        if self._effective_migration:
            encoded = self.owner._encode_scalar(prop, value)
            if encoded is _REMOVE:
                raise NotAcceptable("absent_collection_entry")
            self._validate_assignment(prop, (encoded,))
        if prop.property_type is T.CONCEPT_INSTANCE:
            self.owner._encode_scalar(prop, value)
            return self._rebind_reference(value)
        return value

    def migration_validator(self, prop):
        if not self._effective_migration:
            return None
        binding = self.bindings[prop.storage_name]
        return dict(binding.metadata).get("validator")

    def _validate_assignment(self, prop, values):
        validator = self.migration_validator(prop)
        if validator is None:
            return
        from gyldan_validator import Result

        rule = _assignment_rule(validator.value, prop.property_type)
        for value in values:
            if (
                value is not _REMOVE
                and rule.evaluate(validator_value(value)) is not Result.PASS
            ):
                raise NotAcceptable("validator_failed")

    def validate_list_replacement(self, prop, before, after):
        original = self.owner._encode_field(prop, before)
        replacement = self.owner._encode_field(prop, after)
        self._validate_assignment(
            prop,
            (value for key, value in replacement.items() if value != original.get(key)),
        )

    def collection(self, obj, name, kind, *, writing):
        if writing:
            self.owner._writable()
        if self.invalid:
            raise NotThere("rolled_back_instance")
        metadata = None
        if self.owner._stale:
            cls = type(obj)
        else:
            metadata = self._describe()
            cls = self._prospective_class(obj, metadata)
        prop = next(
            (
                field
                for field in class_facts(cls).properties.values()
                if field.storage_name == name
            ),
            None,
        )
        if prop is None or not prop.shape.endswith(kind):
            raise SchemaChanged("schema_changed")
        if writing and metadata is not None and metadata.migration_aware:
            self.owner._backend.ensure_migrated(self.identity)
        prop, values = self._read_attribute(obj, prop.attribute)
        if prop.storage_name != name or not prop.shape.endswith(kind):
            raise SchemaChanged("schema_changed")
        return prop, values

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
        return (
            not self.committed
            and tx is not None
            and tx.active
            and tx.failure is None
            and not tx._info.rollback_only
        )

    def _describe_attribute(self, obj, attribute, prior):
        metadata = self._describe()
        if prior is None and not (self.migration_aware or metadata.migration_aware):
            raise AttributeError(attribute)
        cls = self._prospective_class(obj, metadata)
        selected = class_facts(cls).properties.get(attribute)
        if selected is None:
            if prior is not None:
                if not self.committed and metadata.migration_aware:
                    self.owner._read_from_provider(
                        self.owner._backend.get_instance, self.identity
                    )
                self.accept_schema(obj, metadata)
            raise AttributeError(attribute)
        return selected, metadata

    def _read_attribute(self, obj, attribute):
        if self.invalid:
            raise NotThere("rolled_back_instance")
        prop = self.facts.properties.get(attribute)
        if prop is not None and prop.storage_name in self.working:
            self.owner._sync_transaction()
            if self.owner._stale:
                self._alive()
                return prop, self.working[prop.storage_name]
            selected, metadata = self._describe_attribute(obj, attribute, prop)
            if selected.storage_name in self.working:
                self.accept_schema(obj, metadata)
                if selected.storage_name in self.working:
                    return selected, self.working[selected.storage_name]
            prop = selected
        elif prop is None:
            try:
                prop, _ = self._describe_attribute(obj, attribute, None)
            except NotAllowed as error:
                if error.reason != "storage_closed":
                    raise
                raise AttributeError(attribute) from None
        try:
            reading = self._reading(prop)
        except (NotAcceptable, NotThere) as error:
            unavailable = {"undefined_property", "unknown_property"}
            if prop.shape.endswith("map"):
                unavailable.update(("not_map_property", "wrong_value_kind"))
            if error.reason not in unavailable:
                raise
            selected, _ = self._describe_attribute(obj, attribute, prop)
            if selected == prop:
                raise
            prop = selected
            reading = self._reading(prop)

        cls = self._prospective_class(obj, reading.metadata)
        selected = class_facts(cls).properties.get(attribute)
        if selected is not None and (
            selected.storage_name != prop.storage_name or selected.shape != prop.shape
        ):
            reading = self._reading(selected)
            updated = self._prospective_class(obj, reading.metadata)
            if class_facts(updated).properties.get(attribute) != selected:
                raise SchemaChanged("schema_changed")
        self.accept_schema(obj, reading.metadata)
        if selected is None:
            raise AttributeError(attribute)
        name = selected.storage_name
        self.cache[name] = reading
        if self.owner._fixed and selected.shape == "scalar" and not self.committed:
            if self._fixed_readings is None:
                self._fixed_readings = {}
            self._fixed_readings[name] = reading
        value = self._decode(reading, selected, self.committed)
        if not in_migration_callback() and self._mutable() and selected.shape in _MANY:
            self._touch(name, selected, reading)
            self.working[name] = value
        return selected, value

    def read_attribute(self, obj, attribute):
        prop, value = self._read_attribute(obj, attribute)
        name = prop.storage_name
        if prop.shape in _MANY:
            if self._mutable():
                kind = "list" if prop.shape.endswith("list") else "map"
                key = name, kind
                if key not in self.collections:
                    view = ListView if prop.shape.endswith("list") else MapView
                    self.collections[key] = view(obj, name)
                return self.collections[key]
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

    def map_entry_deleted(self, name, key):
        if key in self.staged[name]:
            self.map_deletions.setdefault(name, set()).add(key)

    def set_attribute(self, obj, attribute, value):
        reject_migration_reentry()
        if self.committed:
            raise NotAllowed("current_read_only")
        self.owner._writable()
        self._alive()
        prop, metadata = self._describe_attribute(
            obj, attribute, self.facts.properties.get(attribute)
        )
        if metadata.migration_aware:
            self.owner._backend.ensure_migrated(self.identity)
        self.accept_schema(obj, metadata)
        name = prop.storage_name
        self._validate_assignment(prop, self.owner._encode_field(prop, value).values())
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
            self._touch(name, prop, self._reading(prop))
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
                    and all(
                        key.kind == "integer" and key.value >= 0 for key in original
                    )
                    and list(values.values())
                    == [original[key] for key in sorted(original)]
                ):
                    # Compact list views preserve the stored positions when their
                    # typed values are unchanged, including after a flushed edit.
                    values = original
            if name == "default":
                desired_default = values
            previous = self.staged[name]
            if prop.shape.endswith("map"):
                result.extend(self._map_changes(name, previous, values))
                continue
            for key in dict.fromkeys((*previous, *values)):
                old, new = previous.get(key, _REMOVE), values.get(key, _REMOVE)
                if old is new or old == new:
                    continue
                result.append((name, key, new, False))

        if desired_default and any(name == "property_type" for name, _, _, _ in result):
            key = QueryKey(None)
            old = self.staged["default"].get(key, _REMOVE)
            new = desired_default.get(key, _REMOVE)
            if old is not _REMOVE and new is not _REMOVE:
                # A type revision must go between removing and restoring the default.
                result.append(("default", key, _REMOVE, False))
                if old == new:
                    result.append(("default", key, new, False))
        return result

    def _map_changes(self, name, previous, values):
        yield from ((name, key, _REMOVE, False) for key in previous if key not in values)
        positions = {key: index for index, key in enumerate(previous)}
        reinserted = self.map_deletions.get(name, ())
        last = -1
        moving = False
        for key, value in values.items():
            position = positions.get(key, -1)
            moving |= position <= last or key in reinserted
            if moving:
                yield name, key, value, position >= 0
            elif previous[key] != value:
                yield name, key, value, False
            last = position

    def clear(self):
        self.working.clear()
        self.initial.clear()
        self.staged.clear()
        self.map_deletions.clear()
        self.cache.clear()
        self._fixed_readings = None


class _CurrentState(_State):
    committed = True

    def __init__(self, state):
        self.state = state
        self.owner = state.owner
        self.identity = state.identity
        self.facts = state.facts
        self.bindings = state.bindings
        self.migration_aware = state.migration_aware
        self._effective_migration = state._effective_migration
        self.schema_view = state.schema_view
        self.cache = {}
        self._fixed_readings = None
        self.working = {}
        self.initial = {}
        self.staged = {}
        self.map_deletions = {}

    @property
    def invalid(self):
        return self.state.invalid


class Transaction:
    def __init__(self, owner):
        self.owner = owner
        self.active = False
        self.change_number = None
        self.participants = {}
        self.created = []
        self.failure = None
        self._rollback_only = None
        self._info = None
        self._adopted = None
        self._typed_create = None

    @property
    def attempt(self):
        return None if self._info is None else self._info.attempt

    @property
    def origin(self):
        return None if self._info is None else self._info.origin

    def _bind(self, info):
        self._info = info
        self.active = True

    def __enter__(self):
        reject_migration_reentry()
        if self.owner._fixed or self.owner._stale:
            raise NotAllowed("fixed" if self.owner._fixed else "stale_after_io_failure")
        active = self.owner._sync_transaction()
        if active is not None and (
            active.failure is not None
            or active._info.rollback_only
            or active.origin is not TransactionOrigin.MIGRATION_READ
        ):
            raise NotAllowed("transaction_open")
        self.change_number = None
        self.failure = None
        self._rollback_only = None
        self._adopted = None
        transaction = active if active is not None else self
        if active is None:
            self.participants.clear()
            self.created.clear()
            self._typed_create = None
        try:
            self.owner._backend.start_transaction()
        except StagingIOError as error:
            # __enter__ has not returned, so Python will never call __exit__.
            # A streamed BEGIN failure must not strand its end notification.
            transaction._staging_failed(error)
            transaction._end_failed()
        info = self.owner._backend.transaction_info()
        if info is None or (active is not None and info.attempt != active.attempt):
            raise NotAllowed("migration_capture_changed")
        transaction._bind(info)
        self.owner._transaction = transaction
        if transaction is not self:
            self._adopted = transaction
        return transaction

    def _flush(self):
        if self.owner._writable() is not self:
            raise NotAllowed("migration_capture_changed")
        try:
            self._apply_changes()
        except StagingIOError as error:
            self._staging_failed(error)
            raise

    def _apply_changes(self):
        operations = [
            (state, name, key, value, move)
            for state in self.participants.values()
            for name, key, value, move in state.changes()
        ]

        def priority(item):
            _, name, _, value, _ = item
            if name == "default" and value is _REMOVE:
                return 0
            if name == "property_type":
                return 1
            if name == "default":
                return 3
            return 4 if name in {"properties", "extends"} else 2

        # A later edit may be refused. Record each successful provider mutation
        # so a retry or reversion starts from the edits the provider has accepted.
        for state, name, key, value, move in sorted(operations, key=priority):
            instance = self.owner._backend.get_instance(state.identity)
            if value is _REMOVE:
                if key.value is None:
                    instance.remove_property(name)
                else:
                    instance.remove_keyed_property(name, key)
                state.staged[name].pop(key, None)
            else:
                if move:
                    instance.move_map_entry_to_end(name, key, value)
                    state.staged[name].pop(key, None)
                else:
                    instance.set_keyed_property(name, key, value)
                state.staged[name][key] = value
            if name in state.map_deletions:
                state.map_deletions[name].discard(key)

    def __exit__(self, exc_type, exc, traceback):
        reject_migration_reentry()
        transaction = self._adopted if self._adopted is not None else self
        if transaction.active:
            transaction._finish(commit=exc is None, body=exc)
        return False

    def _finish(self, *, commit, body=None):
        if self.owner._sync_transaction() is not self:
            if body is not None:
                return None
            raise NotAllowed("migration_capture_changed")
        try:
            if isinstance(body, StagingIOError):
                self._staging_failed(body)
            if self.failure is not None:
                self._end_failed()
            if body is not None:
                self._discard(body)
                return None
            if not commit:
                try:
                    self.owner._backend.rollback()
                finally:
                    self._clear()
                    for obj in self.created:
                        obj._state.invalid = True
                return None
            if self._rollback_only is not None:
                self._discard(self._rollback_only)
                raise self._rollback_only
            try:
                if not self._info.rollback_only:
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
                return self.change_number
        finally:
            self.active = False
            if self.owner._transaction is self:
                self.owner._transaction = None

    def _staging_failed(self, error):
        if self.failure is None:
            self.failure = error
            self._typed_create = None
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
        self._typed_create = None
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
