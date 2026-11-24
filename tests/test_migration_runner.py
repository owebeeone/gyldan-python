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
        return tuple(key for property_name, key in self.values if property_name == name)

    def reference(self, target):
        raise AssertionError(target)

    def set(self, name, value, key=None):
        self.writes.append((name, QueryKey(key), value))
        self.values[name, QueryKey(key)] = value

    def remove(self, name, key=None):
        self.writes.append((name, QueryKey(key), None))
        self.values.pop((name, QueryKey(key)), None)


def setup_pair(runner, source):
    version = Version((LayerChange(uid(1), 1),))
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
