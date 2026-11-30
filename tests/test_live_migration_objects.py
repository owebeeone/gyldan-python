"""Object dispatch and transaction ownership tests over a controlled provider view."""

from dataclasses import replace

import pytest
from gyldan.migrations import install
from gyldan_core import (
    NotAcceptable,
    NotAllowed,
    PropertyType,
    PropertyValue,
    TransactionOrigin,
)
from gyldan_core.validation import value
from gyldan_testing import MemoryStorage

from gyldan import ObjectHandle, concept, current, instance_id


@concept
class Run:
    title: str
    duration: int
    minutes: int


@concept
class ExtendedRun(Run):
    detail: str


class TargetView:
    """Expose a selected schema and record conversion using ordinary store edits."""

    def __init__(self, backend, concept_id, *, published=False):
        self.backend = backend
        self.concept_id = concept_id
        self.published = published
        self.staged = False
        self.origin = None
        self.begins = 0
        self.adoptions = 0
        self.conversions = 0
        self.fail_conversion = False

    def __getattr__(self, name):
        return getattr(self.backend, name)

    def start_transaction(self):
        if self.origin is TransactionOrigin.MIGRATION_READ:
            self.adoptions += 1
        else:
            self.backend.start_transaction()
            self.begins += 1
        self.origin = TransactionOrigin.EXPLICIT_USER

    def transaction_info(self):
        info = self.backend.transaction_info()
        return None if info is None else replace(info, origin=self.origin)

    def commit(self):
        result = self.backend.commit()
        self.published |= self.staged
        self.staged = False
        self.origin = None
        return result

    def rollback(self):
        self.backend.rollback()
        self.staged = False
        self.origin = None

    def at(self, version):
        return type(self)(self.backend.at(version), self.concept_id)

    def snapshot(self, *, committed=False):
        return type(self)(
            self.backend.snapshot(committed=committed),
            self.concept_id,
            published=self._visible(committed),
        )

    def _visible(self, committed):
        return self.published or (self.staged and not committed)

    def _graph(self, graph, *, committed=False):
        target = self._visible(committed)
        removed = {"duration", "archive"} if target else {"minutes"}
        result = dict(graph)
        for identity, descriptor in graph.items():
            if (
                identity != self.concept_id
                and self.concept_id not in descriptor.parents
            ):
                continue
            properties = []
            for prop in descriptor.properties:
                if prop.name in removed:
                    continue
                if target and prop.name in {"ratings", "minutes", "scores"}:
                    validator = PropertyValue(
                        (value >= 0).to_json(), PropertyType.STRING
                    )
                    prop = replace(
                        prop, metadata=(*prop.metadata, ("validator", validator))
                    )
                properties.append(prop)
            result[identity] = replace(descriptor, properties=tuple(properties))
        return result

    def schema(self, concept_id):
        return self._graph(self.backend.schema(concept_id))

    def describe_instance(self, identity, *, committed=False):
        metadata = self.backend.describe_instance(identity)
        return replace(
            metadata,
            descriptors=self._graph(metadata.descriptors, committed=committed),
            migration_aware=self._visible(committed)
            and self.backend.concept_is_a(metadata.concept_id, self.concept_id),
        )

    def get_instance(self, identity):
        instance = self.backend.get_instance(identity)
        if (
            not self.is_fixed()
            and self._visible(False)
            and self.backend.concept_is_a(instance.get_concept_id(), self.concept_id)
            and instance.get_property_or("minutes") is None
        ):
            if self.origin is None:
                self.backend.start_transaction()
                self.origin = TransactionOrigin.MIGRATION_READ
                self.begins += 1
                try:
                    self.ensure_migrated(identity)
                except BaseException:
                    self.rollback()
                    raise
            else:
                self.ensure_migrated(identity)
        return instance

    def ensure_migrated(self, identity):
        assert self.transaction_info() is not None
        if self.fail_conversion:
            raise NotAcceptable("migration_failed")
        instance = self.backend.get_instance(identity)
        if instance.get_property_or("minutes") is not None:
            return False
        minutes = instance.get_property("duration").value // 60
        instance.set_property("minutes", PropertyValue(minutes, PropertyType.BIGINT))
        instance.set_keyed_property(
            "ratings", "computed", PropertyValue(minutes, PropertyType.NUMBER)
        )
        self.conversions += 1
        return True

    def reading(self, identity, name, *, cached, entries, committed, entry_order="canonical"):
        metadata = self.describe_instance(identity, committed=committed)
        properties = metadata.descriptors[metadata.concept_id].properties
        definition = next((prop for prop in properties if prop.name == name), None)
        if definition is None:
            raise NotAcceptable("undefined_property")
        if metadata.migration_aware and not committed:
            self.get_instance(identity)
        reading = self.backend.reading(
            identity, name, entries=entries, committed=committed, entry_order=entry_order
        )
        return replace(
            reading,
            definition=definition,
            metadata=self.describe_instance(identity, committed=committed),
        )


@pytest.fixture
def migration_world():
    backend = MemoryStorage().get_handle("main")
    seed = ObjectHandle(backend)
    with seed.transaction():
        run = seed.define(Run)
        for name, shape in (("ratings", "map"), ("archive", "map"), ("scores", "list")):
            run.properties[name] = seed.create(
                "property",
                name=name,
                property_type="number",
                shape=shape,
                required=False,
            )
    with seed.transaction():
        seed.define(ExtendedRun)
    with seed.transaction():
        first = seed.create(
            "Run", title="First", duration=125, ratings={True: -2}, scores=[-2]
        )
        second = seed.create(
            "ExtendedRun", title="Second", duration=330, detail="Derived"
        )
    controlled = TargetView(backend, instance_id(run))
    handle = ObjectHandle(controlled)
    return controlled, handle, handle.get(instance_id(first)), instance_id(second)


def test_staged_shape_refresh_preserves_aliases_and_rollback_restores_them(
    migration_world,
):
    backend, handle, record, other_id = migration_world
    original = type(record)
    derived = handle.get(other_id)
    original_derived = type(derived)
    fixed = handle.at(handle.get_version()).get(instance_id(record))
    committed = current(record)
    with handle.transaction():
        ratings = record.ratings
        archive = record.archive
        scores = record.scores
        assert not hasattr(record, "minutes")
        backend.staged = True
        assert record.minutes == 2
        assert type(record) is not original
        assert handle.get(instance_id(record)) is record
        assert not hasattr(record, "duration")
        assert ratings["computed"] == 2
        with pytest.raises(NotAllowed, match="schema_changed"):
            len(archive)
        with pytest.raises(NotAcceptable, match="validator_failed"):
            ratings[True] = -2
        with pytest.raises(NotAcceptable, match="validator_failed"):
            record.minutes = -1
        with pytest.raises(NotAcceptable, match="validator_failed"):
            scores[0] = -2
        with pytest.raises(NotAcceptable, match="validator_failed"):
            scores.insert(0, 3)
        scores.append(4)
        assert scores == [-2, 4]
        ratings[1] = 5
        assert record.ratings is ratings
        assert ratings[True] == -2
        assert derived.minutes == 5
        assert handle.get(other_id) is derived
        assert isinstance(derived, type(record))
        assert type(derived) is not original_derived and derived.detail == "Derived"
        assert backend.conversions == 2
        assert committed.duration == 125 and fixed.duration == 125
        assert not hasattr(committed, "minutes") and not hasattr(fixed, "minutes")
        handle.rollback()

    assert record.duration == 125
    assert type(record) is original
    assert derived.duration == 330 and type(derived) is original_derived
    assert handle.get(instance_id(record)) is record
    assert list(archive) == []
    assert ratings == {True: -2}
    assert scores == [-2]
    assert not hasattr(record, "minutes")


def test_implicit_reads_adopt_the_exact_attempt_and_commit(migration_world):
    backend, handle, record, other_id = migration_world
    historical = handle.at(handle.get_version()).get(instance_id(record))
    committed = current(record)
    deferred = handle.transaction()
    backend.published = True
    assert record.minutes == 2
    assert handle.in_transaction()
    first_info = backend.transaction_info()
    assert first_info.origin is TransactionOrigin.MIGRATION_READ
    assert not hasattr(record, "duration")
    with deferred as explicit:
        assert explicit.attempt == first_info.attempt
        assert explicit.origin is TransactionOrigin.EXPLICIT_USER
        assert handle.get(other_id).minutes == 5
        assert backend.begins == backend.adoptions == 1
        assert committed.minutes is None
        assert historical.duration == 125
    assert not handle.in_transaction()
    assert committed.minutes == 2
    assert record.minutes == 2
    assert backend.begins == 1


def test_implicit_rollback_retries_and_manual_commit_saves_read_only_work(
    migration_world,
):
    backend, handle, record, _ = migration_world
    backend.published = True
    assert record.minutes == 2
    handle.rollback()
    assert not handle.in_transaction()
    assert current(record).minutes is None
    assert record.minutes == 2
    assert backend.begins == backend.conversions == 2
    assert handle.commit() == handle.get_version().layers[0].change_number
    assert not handle.in_transaction()
    assert current(record).minutes == 2


def test_write_through_held_alias_converts_before_buffering_and_equal_valid_is_noop(
    migration_world,
):
    backend, handle, record, _ = migration_world
    backend.published = True
    with handle.transaction():
        record.minutes = 8
        assert backend.conversions == 1
        assert (
            backend.backend.get_instance(instance_id(record))
            .get_property("minutes")
            .value
            == 2
        )
        assert record.minutes == 8

    committed = handle.get_version()
    with handle.transaction():
        record.minutes = 8
    assert handle.get_version() == committed
    assert current(record).minutes == 8


def test_failed_conversion_does_not_change_held_class_or_strand_a_writer(
    migration_world,
):
    backend, handle, record, _ = migration_world
    original = type(record)
    backend.published = True
    backend.fail_conversion = True
    with pytest.raises(NotAcceptable, match="migration_failed"):
        _ = record.minutes
    assert type(record) is original
    assert not handle.in_transaction()
    backend.fail_conversion = False
    assert record.minutes == 2
    handle.rollback()


def test_an_earlier_converted_read_stays_staged_after_later_failure(migration_world):
    backend, handle, record, other_id = migration_world
    backend.published = True
    assert record.minutes == 2
    attempt = backend.transaction_info().attempt
    backend.fail_conversion = True
    with pytest.raises(NotAcceptable, match="migration_failed"):
        handle.get(other_id)
    assert backend.transaction_info().attempt == attempt
    assert record.minutes == 2
    handle.commit()
    assert current(record).minutes == 2


def test_facade_does_not_flush_an_ended_attempt_into_a_replacement(migration_world):
    backend, handle, record, _ = migration_world
    with (
        pytest.raises(NotAllowed, match="migration_capture_changed"),
        handle.transaction() as previous,
    ):
        record.title = "old unflushed edit"
        backend.rollback()
        backend.start_transaction()
        replacement = backend.transaction_info().attempt
        assert previous.attempt != replacement
    assert handle.in_transaction()
    assert backend.transaction_info().attempt == replacement
    assert record.title == "First"
    handle.rollback()


def test_install_uses_the_callers_active_transaction(migration_world):
    backend, handle, _, _ = migration_world
    with pytest.raises(NotAllowed, match="no_transaction"):
        install(handle)
    with handle.transaction() as transaction:
        install(handle)
        assert backend.transaction_info().attempt == transaction.attempt
        assert backend.get_concept("Migration").get_instance_id()
