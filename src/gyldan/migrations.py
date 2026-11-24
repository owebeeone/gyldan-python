"""Read-only migration authoring and the trusted stored Python runner."""

import builtins
import importlib.metadata
import importlib.util
import keyword
import os
import sys
import sysconfig
import unicodedata
import weakref
from collections.abc import Callable, Mapping, MutableMapping, MutableSequence
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from gyldan_core import (
    ROOT_CONCEPT_ID,
    ROOT_PROPERTY_CONCEPT_ID,
    DatabaseIdentity,
    MigrationAssessment,
    MigrationFailed,
    MigrationInvocation,
    MigrationNew,
    MigrationOld,
    MigrationOutcome,
    MigrationProposal,
    MigrationReportRow,
    MigrationRunner,
    NotAcceptable,
    NotAllowed,
    PreparedMigration,
    PropertyDescriptor,
    PythonMigrationScript,
    ValidatorRetention,
)
from gyldan_core import PropertyType as T
from gyldan_core import PropertyValue as V
from gyldan_core.migrations import (
    canonical_digest,
    canonical_json,
    migration_callback,
    parse_canonical_json,
    reject_migration_reentry,
)

from .concepts import definition_from_class, is_declaration
from .keys import KeyMap
from .objects import (
    _MANY,
    _REMOVE,
    ObjectHandle,
    _ClassSpace,
    _encode_field,
    _encode_nonreference,
)

_RUNNER = "gyldan.python_migration.v1"
_MAX_SOURCE = 1024 * 1024
_MAX_MODULES = 256
_BUILTIN_RUNNER = object()
_PREPARED = {}


@dataclass(frozen=True)
class MigrationReport:
    complete: bool
    eligible: bool
    blocking_count: int
    counts: tuple[tuple[MigrationOutcome, int], ...]
    token: MigrationAssessment | None


class RuntimeResolver(Protocol):
    """Host attestation of an environment and verification of declared module artifacts."""

    def environment_digest(self) -> str: ...
    def module_digest(self, name: str) -> str: ...


def _require_digest(digest):
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(digit not in "0123456789abcdef" for digit in digest)
    ):
        raise NotAllowed("migration_dependency_changed")
    return digest


class _LocalResolver:
    """Fingerprint locally installed code without changing the environment."""

    def __init__(self):
        self._artifacts = {}

    def _file_digest(self, path):
        try:
            path = Path(path)
            stat = path.stat()
            stamp = (
                stat.st_dev,
                stat.st_ino,
                stat.st_size,
                stat.st_mtime_ns,
                stat.st_ctime_ns,
            )
            saved = self._artifacts.get(path)
            if saved is not None and saved[0] == stamp:
                return saved[1]
            digest = sha256(path.read_bytes()).hexdigest()
        except OSError as error:
            raise NotAllowed("migration_dependency_changed") from error
        self._artifacts[path] = stamp, digest
        return digest

    def module_digest(self, name):
        try:
            spec = importlib.util.find_spec(name)
        except (ImportError, AttributeError, ValueError) as error:
            raise NotAllowed("migration_dependency_changed", name) from error
        if spec is None or spec.origin is None:
            raise NotAllowed("migration_dependency_changed", name)
        if spec.origin in {"built-in", "frozen"}:
            return canonical_digest(
                [name, spec.origin, self._file_digest(sys.executable)]
            ).hex()
        return self._file_digest(spec.origin)

    def environment_digest(self):
        package_roots = (
            Path(__file__).parent,
            Path(sys.modules["gyldan_core"].__file__).parent,
        )
        packages = []
        for root in package_roots:
            packages.append(
                [
                    root.name,
                    [
                        [path.name, self._file_digest(path)]
                        for path in sorted(root.glob("*.py"))
                    ],
                ]
            )
        for name in ("astichi", "yidl", "lark"):
            distribution = importlib.metadata.distribution(name)
            files = [
                [path.as_posix(), self._file_digest(distribution.locate_file(path))]
                for path in sorted(distribution.files or ())
                if (
                    path.parts[0] == name
                    or path.name.startswith("_astichi_native_engine.")
                )
                and path.suffix in {".py", ".pyd", ".so", ".dll"}
            ]
            if not files:
                raise NotAllowed("migration_dependency_changed", name)
            packages.append([name, distribution.version, files])
        runtime = [self._file_digest(sys.executable)]
        lib_name = sysconfig.get_config_var("LDLIBRARY")
        lib_dir = sysconfig.get_config_var("LIBDIR")
        if lib_name and lib_dir and (Path(lib_dir) / lib_name).is_file():
            runtime.append(self._file_digest(Path(lib_dir) / lib_name))
        elif sys.platform == "win32":
            library = f"python{sys.version_info.major}{sys.version_info.minor}.dll"
            runtime.append(self._file_digest(Path(sys.base_prefix) / library))
        return canonical_digest(
            [sys.version, runtime, packages, os.environ.get("ASTICHI_LOWER_ENGINE")]
        ).hex()


class PythonMigrationRunner:
    """Execute trusted stored Python with a verified host runtime manifest."""

    def __init__(self, *, modules=(), resolver: RuntimeResolver | None = None):
        modules = tuple(modules)
        if (
            len(modules) > _MAX_MODULES
            or any(
                not isinstance(name, str)
                or not all(_identifier_part(part) for part in name.split("."))
                for name in modules
            )
            or len(set(modules)) != len(modules)
        ):
            raise NotAcceptable("invalid_migration", "Invalid declared module names")
        self._modules = tuple(sorted(modules))
        self._resolver = _LocalResolver() if resolver is None else resolver

    def runtime_manifest(self) -> str:
        with migration_callback():
            try:
                environment = _require_digest(self._resolver.environment_digest())
                modules = [
                    [name, _require_digest(self._resolver.module_digest(name))]
                    for name in self._modules
                ]
            except NotAllowed:
                raise
            except Exception as error:
                raise NotAllowed("migration_dependency_changed") from error
        cache_tag = sys.implementation.cache_tag
        if not cache_tag:
            raise NotAllowed("migration_runtime_mismatch")
        return canonical_json(
            {
                "runner": _RUNNER,
                "implementation": sys.implementation.name,
                "python_version": sys.version.split()[0],
                "cache_tag": cache_tag,
                "environment_digest": environment,
                "modules": modules,
            }
        ).decode("utf-8")

    def _load(self, invocation, manifest):
        info = invocation.script
        expected = dict(manifest["modules"])

        def verified_import(name, globals=None, locals=None, fromlist=(), level=0):
            intrinsic = {"__future__", "gyldan", "gyldan.migrations", "gyldan_core"}
            if level or (name not in intrinsic and name not in expected):
                raise NotAllowed("migration_dependency_changed", name)
            if (
                name in expected
                and self._resolver.module_digest(name) != expected[name]
            ):
                raise NotAllowed("migration_dependency_changed", name)
            return builtins.__import__(name, globals, locals, fromlist, level)

        namespace = {
            "__name__": "gyldan.stored_migration",
            "__builtins__": {**vars(builtins), "__import__": verified_import},
        }
        source = _source_bytes(info.source)
        if info.source_digest != sha256(source).digest():
            raise NotAcceptable("invalid_migration", "Stored source digest differs")
        _identifier(info.class_name, "converter class name")
        code = compile(
            info.source, f"<{invocation.migration}>", "exec", dont_inherit=True
        )
        exec(code, namespace)  # noqa: S102 -- explicitly enabled trusted stored source
        converter = namespace.get(info.class_name)
        if (
            not isinstance(converter, type)
            or converter.__module__ != namespace["__name__"]
            or converter.__qualname__ != info.class_name
        ):
            raise NotAcceptable(
                "invalid_migration", "Missing top-level converter class"
            )
        method = getattr(converter(), "migrator", None)
        if not callable(method):
            raise NotAcceptable(
                "invalid_migration", "Converter has no callable migrator"
            )
        return method

    def invoke(
        self,
        invocation: MigrationInvocation,
        old_record: MigrationOld,
        new_record: MigrationNew,
    ) -> None:
        phase = "load"
        with migration_callback(), _RecordContext() as records:
            try:
                expected = invocation.script.runtime_manifest
                supplied = self.runtime_manifest()
                manifest = parse_canonical_json(supplied)
                if supplied != expected:
                    previous = parse_canonical_json(expected)
                    identity = (
                        "runner",
                        "implementation",
                        "python_version",
                        "cache_tag",
                    )
                    reason = (
                        "migration_dependency_changed"
                        if isinstance(previous, dict)
                        and all(
                            previous.get(key) == manifest.get(key) for key in identity
                        )
                        else "migration_runtime_mismatch"
                    )
                    raise NotAllowed(reason)
                method = self._load(invocation, manifest)
                phase = "copy"
                old = records.wrap(old_record)
                new = records.wrap(new_record, target=True, writable=True)
                phase = "execute"
                if method(old, new) is not None:
                    raise NotAcceptable("invalid_migration_result")
            except Exception as error:
                if isinstance(error, NotAllowed) and error.reason in {
                    "migration_runtime_mismatch",
                    "migration_dependency_changed",
                }:
                    raise
                reason = (
                    "invalid_migration_result"
                    if isinstance(error, NotAcceptable)
                    and error.reason == "invalid_migration_result"
                    else "migration_failed"
                )
                raise MigrationFailed(
                    invocation.migration,
                    invocation.handle,
                    invocation.record,
                    phase=phase,
                    reason=reason,
                ) from error


def _identifier_part(value):
    return (
        isinstance(value, str)
        and value.isidentifier()
        and not keyword.iskeyword(value)
        and unicodedata.normalize("NFKC", value) == value
    )


def _identifier(value, label):
    if not _identifier_part(value):
        raise NotAcceptable("invalid_migration", f"Invalid {label}")
    return value


def _source_bytes(source):
    if type(source) is not str or not source:
        raise NotAcceptable("invalid_migration", "Expected Python source text")
    try:
        source = source.encode("utf-8")
    except UnicodeEncodeError as error:
        raise NotAcceptable(
            "invalid_migration", "Invalid Python source UTF-8"
        ) from error
    if len(source) > _MAX_SOURCE:
        raise NotAcceptable("value_too_large")
    return source


class _RecordContext:
    def __init__(self):
        self.active = True
        self.classes = _ClassSpace(DatabaseIdentity()), _ClassSpace(DatabaseIdentity())

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.active = False

    def wrap(self, raw, *, target=False, writable=False):
        view_type = _TargetView if writable else _ReadView
        view = view_type(self, raw, target)
        snapshot = view.schema
        graph = {descriptor.identity: descriptor for descriptor in snapshot.graph}
        identity = view.concept_uuid
        cls = self.classes[target]._class_from_graph(identity, graph)
        return cls(
            _RecordState(view, graph[identity].properties, cls._gyld_facts.properties)
        )


class _ReadView:
    __slots__ = ("_context", "_raw", "_target")

    def __init__(self, context, raw: MigrationOld, target):
        self._context, self._raw, self._target = context, raw, target

    def _check(self):
        if not self._context.active:
            raise NotAllowed("migration_context_ended")

    @property
    def uuid(self):
        self._check()
        return self._raw.uuid

    @property
    def concept_uuid(self):
        self._check()
        return self._raw.concept_uuid

    @property
    def schema(self):
        self._check()
        return self._raw.schema

    def get(self, property, key=None):
        self._check()
        return self._raw.get(property, key)

    def keys(self, property):
        self._check()
        return self._raw.keys(property)

    def reference(self, target_uuid):
        self._check()
        return _ReadView(self._context, self._raw.reference(target_uuid), self._target)

    def _object_reference(self, target_uuid):
        self._check()
        return self._context.wrap(self._raw.reference(target_uuid), target=self._target)


class _TargetView(_ReadView):
    __slots__ = ()

    def set(self, property, value, key=None):
        self._check()
        self._raw.set(property, value, key)

    def remove(self, property, key=None):
        self._check()
        self._raw.remove(property, key)


def migration_view(record) -> MigrationOld | MigrationNew:
    """Return the separate tagged-value API for a generated converter record."""
    state = getattr(record, "_state", None)
    if not isinstance(state, _RecordState):
        raise NotAcceptable("not_migration_record")
    state.view._check()
    return state.view


class _RecordState:
    def __init__(self, view, definitions, facts):
        self.view = view
        self.identity = view.uuid
        self.fields = {fact.storage_name: fact for fact in facts.values()}
        self.definitions = {definition.name: definition for definition in definitions}

    def _target(self):
        self.view._check()
        if not isinstance(self.view, _TargetView):
            raise NotAllowed("migration_source_read_only")
        return self.view

    def _decode(self, value):
        if value is None:
            return None
        if value.property_type is T.CONCEPT_INSTANCE and value.value is not None:
            return self.view._object_reference(value.value)
        return value.value

    def _encode(self, prop, value):
        if value is None:
            if prop.property_type in {T.CONCEPT_INSTANCE, T.NULL}:
                return V(None, prop.property_type)
            return _REMOVE
        if prop.property_type is T.CONCEPT_INSTANCE:
            reference = migration_view(value)
            if reference._context is not self.view._context:
                raise NotAcceptable("foreign_migration_record")
            return V(reference.uuid, T.CONCEPT_INSTANCE)
        return _encode_nonreference(prop, value)

    def read(self, name, *, committed=False):
        prop = self.fields[name]
        if prop.shape not in _MANY:
            value = self.view.get(name)
            if value is None:
                value = self.definitions[name].default
            return self._decode(value)
        if isinstance(self.view, _TargetView) and not committed:
            if prop.shape.endswith("list"):
                return _TargetList(self, prop)
            return _TargetMap(self, prop)
        keys = self.view.keys(name)
        if prop.shape.endswith("list"):
            return tuple(
                self._decode(self.view.get(name, key)) for key in _list_keys(keys)
            )
        return KeyMap(
            ((key, self._decode(self.view.get(name, key))) for key in keys),
            writable=False,
        )

    def _write(self, prop, key, encoded):
        target = self._target()
        if encoded is _REMOVE:
            target.remove(prop.storage_name, key)
        else:
            target.set(prop.storage_name, encoded, key)

    def set(self, name, value):
        self._target()
        prop = self.fields[name]
        if isinstance(value, _TargetList):
            value = list(value)
        assignments = _encode_field(prop, value, self._encode)
        if prop.shape in _MANY:
            for key in self.view.keys(name):
                if key not in assignments:
                    self._write(prop, key, _REMOVE)
        for key, encoded in assignments.items():
            self._write(prop, key, encoded)


class _TargetMap(MutableMapping):
    def __init__(self, state, prop):
        self._state, self._prop = state, prop

    def __iter__(self):
        return iter(self._state.view.keys(self._prop.storage_name))

    def __len__(self):
        return len(self._state.view.keys(self._prop.storage_name))

    def __getitem__(self, key):
        key = KeyMap._key(key)
        value = self._state.view.get(self._prop.storage_name, key)
        if value is None:
            raise KeyError(key)
        return self._state._decode(value)

    def __setitem__(self, key, value):
        key = KeyMap._key(key)
        encoded = self._state._encode(self._prop, value)
        if encoded is _REMOVE:
            raise NotAcceptable("absent_collection_entry")
        self._state._write(self._prop, key, encoded)

    def __delitem__(self, key):
        key = KeyMap._key(key)
        if self._state.view.get(self._prop.storage_name, key) is None:
            raise KeyError(key)
        self._state._write(self._prop, key, _REMOVE)


def _list_keys(keys):
    if any(key.kind != "integer" or key.value < 0 for key in keys):
        raise NotAcceptable("invalid_list_index")
    return tuple(sorted(keys))


class _TargetList(MutableSequence):
    def __init__(self, state, prop):
        self._state, self._prop = state, prop

    def _keys(self):
        return _list_keys(self._state.view.keys(self._prop.storage_name))

    def __len__(self):
        return len(self._keys())

    def __getitem__(self, index):
        keys = self._keys()

        def read(key):
            return self._state._decode(
                self._state.view.get(self._prop.storage_name, key)
            )

        if isinstance(index, slice):
            return [read(key) for key in keys[index]]
        return read(keys[index])

    def __setitem__(self, index, value):
        if isinstance(index, slice):
            values = self[:]
            values[index] = value
            self._state.set(self._prop.storage_name, values)
            return
        key = self._keys()[index]
        encoded = self._state._encode(self._prop, value)
        if encoded is _REMOVE:
            raise NotAcceptable("absent_collection_entry")
        self._state._write(self._prop, key, encoded)

    def __delitem__(self, index):
        keys = self._keys()[index]
        for key in keys if isinstance(index, slice) else (keys,):
            self._state._write(self._prop, key, _REMOVE)

    def insert(self, index, value):
        values = self[:]
        values.insert(index, value)
        self._state.set(self._prop.storage_name, values)


def configure_runner(
    handle: ObjectHandle, runner: MigrationRunner | None = _BUILTIN_RUNNER
) -> None:
    """Set the runner on an idle endpoint. Omission selects the built-in runner."""
    reject_migration_reentry()
    if runner is _BUILTIN_RUNNER:
        runner = PythonMigrationRunner()
    handle._backend.set_migration_runner(runner)
    handle._migration_runner = runner


def _descriptor(field, previous, references):
    kind = T(field.property_type)
    target = references.get(field.target_concept)
    metadata = {} if previous is None else dict(previous.metadata)
    previous_target = metadata.get("target_concept")
    previous_target = None if previous_target is None else previous_target.value
    stored_shape = metadata.get("shape")
    shape = "reference" if kind is T.CONCEPT_INSTANCE else "scalar"
    compatible = (
        previous is not None
        and previous.property_type is kind
        and previous_target == target
        and (stored_shape is None or stored_shape.value == shape)
    )
    if not compatible:
        for name in (
            "target_concept",
            "shape",
            "element_type",
            "value_type",
            "validator",
        ):
            metadata.pop(name, None)
    if target is not None:
        metadata["target_concept"] = V(target, T.CONCEPT_INSTANCE)
    if field.validator:
        metadata["validator"] = V(field.validator, T.STRING)
    return PropertyDescriptor(
        previous.identity if compatible else str(uuid4()),
        field.name,
        kind,
        field.required,
        previous.default if compatible else None,
        tuple(sorted(metadata.items())),
    )


def _proposal_script(handle, migrator):
    if migrator is None:
        return None
    if not isinstance(migrator, Mapping) or set(migrator) != {"source", "class_name"}:
        raise NotAcceptable(
            "invalid_migration", "Expected converter source and class name"
        )
    source = migrator["source"]
    source_digest = sha256(_source_bytes(source)).digest()
    class_name = _identifier(migrator["class_name"], "converter class name")
    if handle._migration_runner is None:
        raise NotAllowed("migration_runner_unavailable")
    with migration_callback():
        manifest = handle._migration_runner.runtime_manifest()
    parse_canonical_json(manifest)
    return PythonMigrationScript(source, class_name, manifest, source_digest)


def _normalize(handle, proposal):
    if isinstance(proposal, MigrationProposal):
        return proposal, None
    names = {
        "definition",
        "name",
        "migrator",
        "validator_policy",
        "depends_on",
        "input_definitions",
        "output_definitions",
    }
    if not isinstance(proposal, Mapping) or set(proposal) - names:
        raise NotAcceptable("invalid_migration", "Expected a schema proposal")
    declaration = proposal.get("definition")
    if not is_declaration(declaration):
        raise NotAcceptable("not_concept_declaration")

    name = _identifier(proposal.get("name", "migration"), "migration name")
    definition = definition_from_class(declaration)
    captured = handle._backend.snapshot(committed=True)
    subject = captured.get_concept(definition.name)
    identity = subject.get_instance_id()
    if identity in {ROOT_CONCEPT_ID, ROOT_PROPERTY_CONCEPT_ID}:
        raise NotAcceptable("protected_concept", definition.name)

    graph = captured.schema(identity)
    source = graph[identity]
    parents = {
        captured.get_concept(parent).get_instance_id() for parent in definition.parents
    }
    if not parents.issubset(source.parents):
        raise NotAcceptable("declaration_parent_mismatch", definition.name)
    own = subject.get_own_property_definitions().keys()
    previous = {field.name: field for field in source.properties}
    inherited = previous.keys() - own
    if conflict := inherited & {field.name for field in definition.properties}:
        raise NotAcceptable("inherited_property_declaration", min(conflict))

    references = {definition.name: identity}
    for field in definition.properties:
        target = field.target_concept
        if target and target not in references:
            references[target] = captured.get_concept(target).get_instance_id()
    properties = [previous[name] for name in inherited]
    properties.extend(
        _descriptor(field, previous.get(field.name), references)
        for field in definition.properties
    )
    try:
        policy = ValidatorRetention(proposal.get("validator_policy", "retain_existing"))
    except ValueError as error:
        raise NotAcceptable("invalid_migration", "Invalid validator policy") from error
    target = replace(
        source, properties=tuple(sorted(properties, key=lambda field: field.name))
    )
    normalized = MigrationProposal(
        identity,
        name,
        (target,),
        _proposal_script(handle, proposal.get("migrator")),
        tuple(proposal.get("depends_on", ())),
        tuple(proposal.get("input_definitions", ())),
        tuple(proposal.get("output_definitions", ())),
        policy,
    )
    return normalized, captured.get_version()


def prepare_schema_change(handle: ObjectHandle, proposal) -> PreparedMigration:
    """Normalize a proposal at the committed publishing view without opening a writer."""
    if handle._backend.in_transaction():
        raise NotAllowed("transaction_open")
    normalized, source_view = _normalize(handle, proposal)
    prepared = handle._backend.prepare_schema_change(normalized)
    if source_view is not None:
        publisher = source_view.layers[0].handle_uuid
        if dict(prepared.versions).get(publisher) != source_view:
            raise NotAllowed("migration_capture_changed")
    identity = id(prepared)

    def discard(reference):
        if _PREPARED.get(identity, (None,))[0] is reference:
            del _PREPARED[identity]

    _PREPARED[identity] = weakref.ref(prepared, discard), handle
    return prepared


def check_migrations(
    prepared: PreparedMigration,
    *,
    report: Callable[[MigrationReportRow], bool] | None = None,
) -> MigrationReport:
    """Scan the prepared views, streaming each report row if requested."""
    endpoint = _PREPARED.get(id(prepared))
    if endpoint is None or endpoint[0]() is not prepared:
        raise NotAllowed("migration_token_stale")

    def deliver(row):
        if report is None:
            return True
        with migration_callback():
            return report(row)

    assessment = endpoint[1]._backend.check_migrations(prepared, deliver)
    return MigrationReport(
        assessment.complete,
        assessment.eligible,
        assessment.blocking_count,
        assessment.counts,
        assessment if assessment.eligible else None,
    )


__all__ = [
    "MigrationReport",
    "PythonMigrationRunner",
    "RuntimeResolver",
    "check_migrations",
    "configure_runner",
    "migration_view",
    "prepare_schema_change",
]
