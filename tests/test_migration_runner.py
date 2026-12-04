import builtins
from dataclasses import replace
from hashlib import sha256

import pytest
from gyldan.migrations import PythonMigrationRunner
from gyldan_core import (
    ConceptDescriptor,
    LayerChange,
    MigrationFailed,
    MigrationInvocation,
    MigrationMode,
    MigrationSchemaSnapshot,
    NotAcceptable,
    NotAllowed,
    PropertyDescriptor,
    PropertyType,
    PropertyValue,
    PythonMigrationScript,
    QueryKey,
    QueryView,
    Version,
)
from gyldan_core.migrations import canonical_digest, encode_graph, in_migration_callback


def uid(number):
    return f"00000000-0000-4000-8000-{number:012}"


def descriptor(number, name, kind, *, default=None, **metadata):
    return PropertyDescriptor(
        uid(number),
        name,
        kind,
        False,
        default,
        tuple(
            (key, PropertyValue(value, PropertyType.STRING))
            for key, value in metadata.items()
        ),
    )


class Raw:
    def __init__(self, schema, values):
        self.schema = schema
        self.uuid = uid(4)
        self.concept_uuid = schema.subject_concept
        self.values = dict(values)
        self.writes = []

    def get(self, name, key=None):
        return self.values.get((name, QueryKey(key)))

    def keys(self, name):
        return tuple(sorted(self.ordered_map_keys(name)))

    def ordered_map_keys(self, name):
        return tuple(key for property_name, key in self.values if property_name == name)

    def reference(self, target):
        raise AssertionError(target)

    def set(self, name, value, key=None):
        self.writes.append((name, QueryKey(key), value))
        self.values[name, QueryKey(key)] = value

    def set_map_replacement_member(self, name, value, key):
        self.values.pop((name, QueryKey(key)), None)
        self.set(name, value, key)

    def remove(self, name, key=None):
        self.writes.append((name, QueryKey(key), None))
        self.values.pop((name, QueryKey(key)), None)


def setup_pair(runner, source):
    version = Version.compose(LayerChange(uid(1), 1))
    concept = uid(2)
    number = PropertyType.NUMBER
    name = descriptor(
        5,
        "get",
        PropertyType.STRING,
        default=PropertyValue("Title", PropertyType.STRING),
    )
    typed_map = descriptor(6, "parts", number, shape="map")
    original = ConceptDescriptor(
        concept,
        "Run",
        (),
        (name, typed_map, descriptor(7, "duration", number)),
        version,
    )
    target = replace(
        original,
        properties=(
            name,
            typed_map,
            descriptor(8, "uuid", number),
            descriptor(9, "minutes", number),
        ),
    )

    def snapshot(identity, descriptor):
        graph = (descriptor,)
        return MigrationSchemaSnapshot(
            uid(identity),
            concept,
            version,
            graph,
            canonical_digest(encode_graph(graph)),
        )

    old_schema = snapshot(10, original)
    new_schema = snapshot(11, target)
    initial = {
        ("parts", QueryKey(True)): PropertyValue(4, number),
        ("parts", QueryKey(1)): PropertyValue(5, number),
        ("parts", QueryKey(1.0)): PropertyValue(6, number),
    }
    old = Raw(
        old_schema,
        {**initial, ("duration", QueryKey(None)): PropertyValue(125, number)},
    )
    new = Raw(new_schema, initial)
    script = PythonMigrationScript(
        source,
        "Split",
        runner.runtime_manifest(),
        sha256(source.encode("utf-8")).digest(),
    )
    return (
        MigrationInvocation(
            uid(12),
            uid(13),
            uid(1),
            old.uuid,
            concept,
            QueryView(version),
            old_schema,
            new_schema,
            script,
            MigrationMode.ASSESSMENT,
            None,
        ),
        old,
        new,
    )


def test_converter_uses_distinct_classes_and_raw_colliding_names(monkeypatch):
    source = """from gyldan.migrations import migration_view

class Split:
    def migrator(self, old, new):
        assert type(old) is not type(new)
        assert not hasattr(old, 'minutes')
        assert not hasattr(new, 'duration')
        old_view = migration_view(old)
        new_view = migration_view(new)
        assert old_view.uuid == new_view.uuid
        assert old_view.concept_uuid == new_view.concept_uuid
        assert old.get == 'Title'
        assert old_view.get('get') is None
        assert list(old.parts.values()) == [4, 5, 6]
        assert old.parts[1] == 5
        assert old.parts[1.0] == 6
        new.minutes, new.uuid = divmod(old.duration, 60)
        new.parts[1] = 9
        capture_migration_views(old, new, old_view, new_view)
"""
    captured = []
    monkeypatch.setattr(
        builtins,
        "capture_migration_views",
        lambda *items: captured.extend(items),
        raising=False,
    )
    runner = PythonMigrationRunner()
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)

    assert not old.writes
    assert new.get("minutes").value == 2
    assert new.get("uuid").value == 5
    assert tuple(new.get("parts", key).value for key in (True, 1, 1.0)) == (4, 9, 6)
    assert len(new.writes) == 3
    for action in (
        lambda: setattr(captured[1], "minutes", 0),
        lambda: captured[3].remove("minutes"),
        lambda: captured[2].get("duration"),
    ):
        with pytest.raises(NotAllowed, match="migration_context_ended"):
            action()
    assert not in_migration_callback()


@pytest.mark.parametrize(
    ("source", "phase", "reason"),
    [
        ("class Split:\n pass\n", "load", "migration_failed"),
        (
            "class Split:\n def migrator(self, old, new): return 1\n",
            "execute",
            "invalid_migration_result",
        ),
        (
            "class Split:\n def migrator(self, old, new): old.duration = 1\n",
            "execute",
            "migration_failed",
        ),
    ],
)
def test_loader_and_execute_errors_preserve_context(source, phase, reason):
    runner = PythonMigrationRunner()
    invocation, old, new = setup_pair(runner, source)
    with pytest.raises(MigrationFailed) as error:
        runner.invoke(invocation, old, new)
    assert error.value.reason == reason
    assert error.value.phase == phase
    assert error.value.migration_uuid == invocation.migration
    assert error.value.handle_uuid == invocation.handle
    assert error.value.record_uuid == invocation.record
    assert error.value.__cause__ is not None
    assert not old.writes
    assert not new.writes
    assert not in_migration_callback()


@pytest.mark.parametrize(
    ("body", "expected", "cause"),
    [
        ("new.minutes = -1", "validator_failed", NotAcceptable),
        (
            "try:\n"
            "            new.minutes = -1\n"
            "        except ValueError:\n"
            "            assert new.minutes is None\n"
            "        raise RuntimeError('independent converter error')",
            "migration_failed",
            RuntimeError,
        ),
    ],
)
def test_assignment_refusal_is_reported_only_when_it_escapes(body, expected, cause):
    source = f"class Split:\n    def migrator(self, old, new):\n        {body}\n"
    runner = PythonMigrationRunner()
    invocation, old, new = setup_pair(runner, source)

    def reject_assignment(name, value, key=None):
        assert name == "minutes" and value.value == -1 and key == QueryKey(None)
        raise NotAcceptable("validator_failed")

    new.set = reject_assignment
    with pytest.raises(MigrationFailed) as failure:
        runner.invoke(invocation, old, new)
    assert failure.value.reason == expected
    assert isinstance(failure.value.__cause__, cause)
    assert not new.writes and new.get("minutes") is None


def test_runner_refuses_changed_artifact_before_loading():
    class Resolver:
        digest = "a" * 64

        def environment_digest(self):
            return "b" * 64

        def module_digest(self, name):
            assert name == "math"
            return self.digest

    resolver = Resolver()
    runner = PythonMigrationRunner(modules=("math",), resolver=resolver)
    source = "raise AssertionError('must refuse before evaluating the stored module')\n"
    invocation, old, new = setup_pair(runner, source)
    resolver.digest = "c" * 64
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)


def test_converter_cannot_mutate_a_buffered_application_transaction(monkeypatch, world):
    from contextvars import Context

    from gyldan_core import HandleEnum

    from gyldan import ObjectHandle

    _, root, handle, _, dune, _, _, _, _ = world
    runner = PythonMigrationRunner()
    invocation, old, new = setup_pair(
        runner,
        """attempt_application_mutations()

class Split:
    def migrator(self, old, new):
        attempt_application_mutations()
        new.minutes = old.duration // 60
""",
    )

    with handle.transaction() as transaction:
        dune.title = "accepted edit"
        dune.tags.append("accepted tag")
        dune.ratings[1] = 4
        warmed_list = dune.tags
        warmed_map = dune.ratings

        def attempt():
            operations = (
                lambda: Context().run(setattr, dune, "title", "forbidden edit"),
                lambda: warmed_list.append("forbidden tag"),
                lambda: warmed_map.__setitem__(1, 5),
                lambda: dune.ratings.__setitem__(2, 6),
                lambda: handle.create_handle(HandleEnum.OVERLAY),
                lambda: transaction.__exit__(None, None, None),
                lambda: ObjectHandle(root).transaction().__enter__(),
            )
            for operation in operations:
                with pytest.raises(NotAllowed, match="migration_transaction_control"):
                    operation()

        monkeypatch.setattr(
            builtins, "attempt_application_mutations", attempt, raising=False
        )
        runner.invoke(invocation, old, new)
        assert transaction.active
        assert dune.title == "accepted edit"
        assert tuple(dune.tags) == ("sf", "classic", "accepted tag")
        assert dune.ratings == {1: 4}

    assert dune.title == "accepted edit"
    assert dune.tags == ("sf", "classic", "accepted tag")
    assert dune.ratings == {1: 4}
    assert new.get("minutes").value == 2


@pytest.fixture
def dependency(tmp_path, monkeypatch):
    import sys

    name = "_gyldan_migration_test_dependency"
    monkeypatch.syspath_prepend(str(tmp_path))
    path = tmp_path / f"{name}.py"
    path.write_bytes(b"VALUE = 7\n")
    try:
        yield name, path
    finally:
        sys.modules.pop(name, None)


def dependency_source(name):
    return f"""import {name}

class Split:
    def migrator(self, old, new):
        new.minutes = {name}.VALUE
"""


def test_prepare_refuses_replaced_artifact_for_a_preloaded_dependency(
    dependency, world
):
    from importlib import import_module

    from gyldan.migrations import configure_runner, prepare_schema_change

    from gyldan import concept

    name, path = dependency
    loaded = import_module(name)
    path.write_bytes(b"VALUE = 8\n")
    assert import_module(name) is loaded and loaded.VALUE == 7

    @concept(name="Book")
    class Replacement:
        title: str

    _, _, handle, *_ = world
    configure_runner(handle, PythonMigrationRunner(modules=(name,)))
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        prepare_schema_change(
            handle,
            {
                "definition": Replacement,
                "migrator": {"source": dependency_source(name), "class_name": "Split"},
            },
        )


def test_verified_source_load_ignores_stale_bytecode_and_reuses_unchanged_code(
    dependency,
):
    import os
    import py_compile

    name, path = dependency
    py_compile.compile(str(path), doraise=True)
    stamp = path.stat()
    path.write_bytes(b"VALUE = 8\n")
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    runner = PythonMigrationRunner(modules=(name,))
    invocation, old, new = setup_pair(runner, dependency_source(name))
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 8

    next_runner = PythonMigrationRunner(modules=(name,))
    assert next_runner.runtime_manifest() == invocation.script.runtime_manifest
    next_runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 8

    path.write_bytes(b"VALUE = 9\n")
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        next_runner.runtime_manifest()


def test_verified_import_detects_replacement_between_verification_and_execution(
    dependency, monkeypatch
):
    import sys

    from gyldan.migrations import _VerifiedSourceLoader

    name, path = dependency
    runner = PythonMigrationRunner(modules=(name,))
    invocation, old, new = setup_pair(runner, dependency_source(name))
    get_code = _VerifiedSourceLoader.get_code

    def replace_artifact(loader, fullname):
        assert fullname == name
        path.write_bytes(b"VALUE = 8\n")
        return get_code(loader, fullname)

    monkeypatch.setattr(_VerifiedSourceLoader, "get_code", replace_artifact)
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)
    assert sys.modules[name].VALUE == 7
    assert not new.writes


def test_preflight_facade_refuses_an_active_publisher(world):
    from gyldan.migrations import check_migrations, prepare_schema_change

    from gyldan import concept

    @concept(name="Book")
    class Replacement:
        title: str
        label: str

    _, _, handle, _, book, *_ = world
    proposal = {"definition": Replacement}
    prepared = prepare_schema_change(handle, proposal)
    with handle.transaction():
        book.title = "pending edit"
        with pytest.raises(NotAllowed, match="transaction_open"):
            prepare_schema_change(handle, proposal)
        with pytest.raises(NotAllowed, match="transaction_open"):
            check_migrations(prepared)
    assert book.title == "pending edit"
    assert check_migrations(prepared).complete


def guarded_annotation():
    raise AssertionError("test must supply its annotation callback")


def test_facade_guards_authoring_callbacks_and_report_truth_testing(world, monkeypatch):
    import sys

    from gyldan.migrations import (
        check_migrations,
        configure_runner,
        prepare_schema_change,
    )
    from gyldan_core import HandleEnum

    from gyldan import concept

    _, _, handle, _, book, *_ = world
    publisher = handle.create_handle(HandleEnum.OVERLAY)
    calls = []

    def attempt(edit_source):
        calls.append(edit_source)
        for action in (
            lambda: setattr(book, "title", "forbidden edit"),
            lambda: handle._transaction.__exit__(None, None, None),
        ):
            with pytest.raises(NotAllowed, match="migration_transaction_control"):
                action()

    def annotation():
        attempt("annotation")
        return str

    class Resolver:
        def environment_digest(self):
            attempt("runtime")
            return "a" * 64

    class Cancel:
        def __bool__(self):
            attempt("decision")
            return False

    monkeypatch.setattr(
        sys.modules[__name__], "guarded_annotation", annotation, raising=False
    )

    @concept(name="Book")
    class Replacement:
        title: "guarded_annotation()"
        label: str

    configure_runner(publisher, PythonMigrationRunner(resolver=Resolver()))
    with handle.transaction():
        book.title = "accepted edit"
        prepared = prepare_schema_change(
            publisher,
            {
                "definition": Replacement,
                "migrator": {
                    "source": "class Split:\n def migrator(self, old, new): pass\n",
                    "class_name": "Split",
                },
            },
        )
        report = check_migrations(prepared, report=lambda row: Cancel())
        assert not report.complete and not report.eligible and report.token is None
        assert sum(count for _, count in report.counts) == 1
        assert calls[0] == "annotation"
        assert "runtime" in calls
        assert calls[-1] == "decision"
        assert calls.count("decision") == 1

    assert book.title == "accepted edit"


def test_host_resolver_can_attest_a_preloaded_native_dependency():
    import math

    class HostResolver:
        def environment_digest(self):
            return "a" * 64

        def module_digest(self, name):
            import sys

            assert name == "math" and sys.modules[name] is math
            return "b" * 64

    runner = PythonMigrationRunner(modules=("math",), resolver=HostResolver())
    source = """from math import isqrt

class Split:
    def migrator(self, old, new):
        new.minutes = isqrt(81)
"""
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 9


@pytest.fixture
def package_dependency(tmp_path, monkeypatch):
    import sys

    name = "_gyldan_migration_test_package"
    monkeypatch.syspath_prepend(str(tmp_path))
    package = tmp_path / name
    package.mkdir()
    initializer = package / "__init__.py"
    initializer.write_bytes(b"")
    child = package / "child.py"
    child.write_bytes(b"VALUE = 7\n")
    try:
        yield name, initializer, child
    finally:
        sys.modules.pop(f"{name}.child", None)
        sys.modules.pop(name, None)


def import_source(import_statement, expression):
    return f"""{import_statement}

class Split:
    def migrator(self, old, new):
        new.minutes = {expression}
"""


@pytest.mark.parametrize("star", [False, True])
def test_from_import_refuses_undeclared_package_child_before_loading(
    package_dependency, star
):
    import sys

    name, initializer, child = package_dependency
    if star:
        initializer.write_bytes(b"__all__ = ['child']\n")
    member = "*" if star else "child"
    source = import_source(f"from {name} import {member}", "child.VALUE")
    runner = PythonMigrationRunner(modules=(name,))
    invocation, old, new = setup_pair(runner, source)
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)
    assert f"{name}.child" not in sys.modules

    child.write_bytes(b"VALUE = 88\n")
    sys.modules.pop(name)
    fresh_runner = PythonMigrationRunner(modules=(name,))
    assert fresh_runner.runtime_manifest() == invocation.script.runtime_manifest
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        fresh_runner.invoke(invocation, old, new)
    assert f"{name}.child" not in sys.modules
    assert not new.writes


@pytest.mark.parametrize("star", [False, True])
def test_from_import_verifies_declared_child_and_refuses_disk_replacement(
    package_dependency, star
):
    name, initializer, child = package_dependency
    if star:
        initializer.write_bytes(b"__all__ = ['child']\n")
        source = import_source(f"from {name} import *", "child.VALUE")
    else:
        source = import_source(
            f"from {name} import child as conversion", "conversion.VALUE"
        )
    runner = PythonMigrationRunner(modules=(name, f"{name}.child"))
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7

    child.write_bytes(b"VALUE = 88\n")
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7
    assert len(new.writes) == 1


def test_from_import_refuses_an_already_loaded_undeclared_exported_module(
    package_dependency,
):
    import sys
    from importlib import import_module

    name, initializer, _ = package_dependency
    initializer.write_bytes(b"VALUE = 7\n")
    runner = PythonMigrationRunner(modules=(name,))
    control = import_source(f"from {name} import VALUE", "VALUE")
    invocation, old, new = setup_pair(runner, control)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7

    sys.modules[name].conversion = import_module(f"{name}.child")
    source = import_source(f"from {name} import conversion", "conversion.VALUE")
    invocation, old, new = setup_pair(runner, source)
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)
    assert sys.modules[f"{name}.child"].VALUE == 7
    assert not new.writes


def test_package_initializer_requires_attested_descendants_for_scalar_exports(
    package_dependency,
):
    import sys

    name, initializer, _ = package_dependency
    initializer.write_bytes(b"from .child import VALUE\n")
    source = import_source(f"from {name} import VALUE", "VALUE")
    incomplete_runner = PythonMigrationRunner(modules=(name,))
    invocation, old, new = setup_pair(incomplete_runner, source)
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        incomplete_runner.invoke(invocation, old, new)
    assert f"{name}.child" not in sys.modules
    assert not new.writes

    runner = PythonMigrationRunner(modules=(name, f"{name}.child"))
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        incomplete_runner.runtime_manifest()


def test_from_import_refuses_stale_alias_for_a_declared_child(package_dependency):
    import sys
    from types import ModuleType

    name, _, _ = package_dependency
    qualified = f"{name}.child"
    runner = PythonMigrationRunner(modules=(name, qualified))
    control = import_source(f"from {name} import child", "child.VALUE")
    invocation, old, new = setup_pair(runner, control)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7

    stale = ModuleType(qualified)
    stale.VALUE = 88
    sys.modules[name].conversion = stale
    source = import_source(f"from {name} import conversion", "conversion.VALUE")
    invocation, old, new = setup_pair(runner, source)
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)
    assert not new.writes


@pytest.mark.parametrize("member", ["VALUE", "*"])
def test_from_import_keeps_ordinary_verified_package_attributes(
    package_dependency, member
):
    name, initializer, _ = package_dependency
    initializer.write_bytes(b"VALUE = 7\n")
    runner = PythonMigrationRunner(modules=(name,))
    source = import_source(f"from {name} import {member}", "VALUE")
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7


def test_host_provenance_can_attest_a_preloaded_module_alias(package_dependency):
    import math
    import sys
    from importlib import import_module

    name, initializer, _ = package_dependency
    initializer.write_bytes(b"import math as arithmetic\n")
    package = import_module(name)
    attested = {name: (package, "b" * 64), "math": (math, "c" * 64)}

    class HostResolver:
        def environment_digest(self):
            return "a" * 64

        def module_digest(self, qualified):
            module, digest = attested[qualified]
            assert sys.modules[qualified] is module
            return digest

    runner = PythonMigrationRunner(modules=(name, "math"), resolver=HostResolver())
    source = import_source(f"from {name} import arithmetic", "arithmetic.isqrt(81)")
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 9


def test_host_resolver_dotted_import_rejects_stale_parent_alias(package_dependency):
    import sys
    from importlib import import_module
    from types import ModuleType

    name, _, _ = package_dependency
    qualified = f"{name}.child"
    child = import_module(qualified)
    attested = {name: (sys.modules[name], "b" * 64), qualified: (child, "c" * 64)}

    class HostResolver:
        def environment_digest(self):
            return "a" * 64

        def module_digest(self, declared):
            module, digest = attested[declared]
            assert sys.modules[declared] is module
            return digest

    runner = PythonMigrationRunner(modules=(name, qualified), resolver=HostResolver())
    source = import_source(f"import {qualified} as conversion", "conversion.VALUE")
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7

    stale = ModuleType(qualified)
    stale.VALUE = 88
    sys.modules[name].child = stale
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7
    assert len(new.writes) == 1


@pytest.mark.parametrize("cached", [False, True])
def test_verified_package_refuses_undeclared_external_helper(
    package_dependency, dependency, cached
):
    import sys
    from importlib import import_module

    name, initializer, _ = package_dependency
    helper, helper_path = dependency
    initializer.write_text(f"from {helper} import VALUE\n", encoding="utf-8")
    if cached:
        assert import_module(helper).VALUE == 7
    source = import_source(f"from {name} import VALUE", "VALUE")
    runner = PythonMigrationRunner(modules=(name,))
    invocation, old, new = setup_pair(runner, source)

    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)
    assert (helper in sys.modules) is cached
    assert not new.writes

    sys.modules.pop(helper, None)
    helper_path.write_bytes(b"VALUE = 88\n")
    assert runner.runtime_manifest() == invocation.script.runtime_manifest
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.invoke(invocation, old, new)
    assert helper not in sys.modules
    assert not new.writes


def test_verified_package_retains_declared_external_helper_digest(
    package_dependency, dependency
):
    import sys

    name, initializer, _ = package_dependency
    helper, helper_path = dependency
    initializer.write_text(f"from {helper} import VALUE\n", encoding="utf-8")
    source = import_source(f"from {name} import VALUE", "VALUE")
    runner = PythonMigrationRunner(modules=(name, helper))
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7
    assert runner.runtime_manifest() == invocation.script.runtime_manifest

    incomplete = PythonMigrationRunner(modules=(name,))
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        incomplete.runtime_manifest()
    sys.modules.pop(helper)
    helper_path.write_bytes(b"VALUE = 88\n")
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.runtime_manifest()


def test_verified_module_functions_use_current_scope_and_leave_host_imports_alone(
    package_dependency, dependency
):
    import sys

    name, initializer, _ = package_dependency
    helper, helper_path = dependency
    initializer.write_text(
        f"def conversion():\n    from {helper} import VALUE\n    return VALUE\n",
        encoding="utf-8",
    )
    limited = PythonMigrationRunner(modules=(name,))
    source = import_source(f"from {name} import conversion", "conversion()")
    invocation, old, new = setup_pair(limited, source)
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        limited.invoke(invocation, old, new)
    assert helper not in sys.modules
    assert not new.writes

    package = sys.modules[name]
    complete = PythonMigrationRunner(modules=(name, helper))
    invocation, old, new = setup_pair(complete, source)
    complete.invoke(invocation, old, new)
    assert new.get("minutes").value == 7
    assert sys.modules[name] is package

    sys.modules.pop(helper)
    helper_path.write_bytes(b"VALUE = 88\n")
    assert package.conversion() == 88
    invocation, old, new = setup_pair(limited, source)
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        limited.invoke(invocation, old, new)
    assert not new.writes


@pytest.mark.parametrize("lazy_helper", [False, True])
def test_verified_package_retains_transitive_relative_initializer_dependencies(
    package_dependency, dependency, lazy_helper
):
    import sys

    name, initializer, child_path = package_dependency
    child = f"{name}.child"
    helper, helper_path = dependency
    if lazy_helper:
        child_path.write_text(
            f"def conversion():\n    from {helper} import VALUE\n    return VALUE\n",
            encoding="utf-8",
        )
        initializer.write_bytes(b"from . import child\nVALUE = child.conversion()\n")
    else:
        child_path.write_text(f"from {helper} import VALUE\n", encoding="utf-8")
        initializer.write_bytes(b"from .child import VALUE\n")

    source = import_source(f"from {name} import VALUE", "VALUE")
    runner = PythonMigrationRunner(modules=(name, child, helper))
    invocation, old, new = setup_pair(runner, source)
    runner.invoke(invocation, old, new)
    assert new.get("minutes").value == 7

    sys.modules.pop(child)
    sys.modules.pop(helper)
    helper_path.write_bytes(b"VALUE = 88\n")
    with pytest.raises(NotAllowed, match="migration_dependency_changed"):
        runner.runtime_manifest()
