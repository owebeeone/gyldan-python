from dataclasses import replace
from itertools import count

import pytest
from gyldan import HandleEnum, ObjectHandle, concept, instance_id
from gyldan.migrations import (
    check_migrations,
    install,
    prepare_schema_change,
    stage_schema_change,
)
from gyldan_core import NotAllowed, StagingIOError
from gyldan_core.migrations import migration_callback
from gyldan_testing import MemoryStorage


@concept
class Price:
    amount: int


@concept(name="Price")
class RevisedPrice:
    amount: int
    label: str | None


@concept
class Unrelated:
    note: str


def _publisher():
    numbers = count(1)
    store = MemoryStorage(ids=lambda: f"c1000000-0000-4000-8000-{next(numbers):012x}")
    handle = ObjectHandle(store.get_handle("root"))
    with handle.transaction():
        install(handle)
        handle.define(Price)
        handle.define(Unrelated)
    with handle.transaction():
        handle.create("Price", amount=3)
        record = handle.create("Unrelated", note="committed")
    return handle, record


def _assess(handle):
    prepared = prepare_schema_change(handle, {"definition": RevisedPrice})
    report = check_migrations(prepared)
    assert report.eligible
    return prepared, report.token


@pytest.fixture
def publisher(monkeypatch):
    handle, record = _publisher()
    backend = handle._backend
    calls = []

    def stage(attempt, prepared, token):
        note = backend.get_instance(instance_id(record)).get_property("note")
        calls.append((attempt, prepared, token, note.value))

    monkeypatch.setattr(backend, "stage_schema_change", stage)
    return handle, record, calls


def test_stage_flushes_caller_edits_and_leaves_the_exact_attempt_open(publisher):
    handle, record, calls = publisher
    alias = ObjectHandle(handle._backend)
    prepared, token = _assess(handle)
    committed = handle.get_version()

    with alias.transaction() as transaction:
        alias.get(instance_id(record)).note = "pending"
        attempt = transaction.attempt
        assert stage_schema_change(transaction, prepared, token) is None
        actual_attempt, actual_prepared, actual_token, note = calls[0]
        assert len(calls) == 1
        assert actual_attempt == attempt == alias._backend.transaction_info().attempt
        assert actual_prepared is prepared
        assert actual_token is token
        assert note == "pending"
        assert handle.get_version() == committed
        alias.rollback()
    assert record.note == "committed"


def test_stage_refuses_inactive_and_replaced_attempts(publisher):
    handle, _, calls = publisher
    prepared, token = _assess(handle)
    backend = handle._backend

    with pytest.raises(NotAllowed, match="no_transaction"):
        stage_schema_change(handle.transaction(), prepared, token)

    with handle.transaction() as replaced:
        previous_attempt = replaced.attempt
        backend.rollback()
        backend.start_transaction()
        new_attempt = backend.transaction_info().attempt
        assert new_attempt != previous_attempt
        with pytest.raises(NotAllowed, match="migration_capture_changed"):
            stage_schema_change(replaced, prepared, token)
        assert backend.transaction_info().attempt == new_attempt
        assert not replaced.active
        assert not calls
        handle.rollback()


def test_stage_refuses_stale_base_before_flushing_pending_edits(publisher):
    handle, record, calls = publisher
    prepared, token = _assess(handle)
    with handle.transaction():
        record.note = "new base"

    with handle.transaction() as transaction:
        record.note = "pending"
        backend = handle._backend
        revision = backend.transaction_info().logical_revision
        with pytest.raises(NotAllowed, match="migration_token_stale"):
            stage_schema_change(transaction, prepared, token)
        assert backend.transaction_info().logical_revision == revision
        assert record.note == "pending"
        assert not calls
        handle.rollback()
    assert record.note == "new base"


def test_stage_refuses_another_endpoint_and_foreign_or_copied_tokens(publisher):
    handle, record, calls = publisher
    child = handle.create_handle(HandleEnum.OVERLAY)
    prepared, token = _assess(handle)
    another_prepared, another_token = _assess(handle)
    foreign, _ = _publisher()
    foreign_prepared, foreign_token = _assess(foreign)
    assert foreign._backend.database_identity() != handle._backend.database_identity()
    assert foreign.get_version() == handle.get_version()

    with child.transaction() as transaction:
        with pytest.raises(NotAllowed, match="migration_token_stale"):
            stage_schema_change(transaction, prepared, token)

    with handle.transaction() as transaction:
        record.note = "pending"
        revision = handle._backend.transaction_info().logical_revision
        for proposal, assessment in (
            (another_prepared, token),
            (prepared, another_token),
            (foreign_prepared, foreign_token),
            (prepared, foreign_token),
            (prepared, replace(token)),
            (prepared, None),
        ):
            with pytest.raises(NotAllowed, match="migration_token_stale"):
                stage_schema_change(transaction, proposal, assessment)
        assert handle._backend.transaction_info().logical_revision == revision
        assert record.note == "pending"
        assert not calls
        handle.rollback()


def test_stage_refuses_callback_reentry_before_flushing(publisher):
    handle, record, calls = publisher
    prepared, token = _assess(handle)
    with handle.transaction() as transaction:
        record.note = "pending"
        revision = handle._backend.transaction_info().logical_revision
        with migration_callback(), pytest.raises(
            NotAllowed, match="migration_transaction_control"
        ):
            stage_schema_change(transaction, prepared, token)
        assert handle._backend.transaction_info().logical_revision == revision
        assert not calls
        handle.rollback()


def test_stage_io_error_invalidates_the_same_attempt(publisher, monkeypatch):
    handle, record, _ = publisher
    prepared, token = _assess(handle)

    def fail(attempt, prepared, token):
        root_id = handle.get_version().layers[0].handle_uuid
        raise StagingIOError(OSError("append failed"), root_id, attempt)

    monkeypatch.setattr(handle._backend, "stage_schema_change", fail)
    with pytest.raises(StagingIOError) as ending:
        with handle.transaction() as transaction:
            record.note = "pending"
            with pytest.raises(StagingIOError) as staging:
                stage_schema_change(transaction, prepared, token)
            assert transaction.failure is staging.value
    assert ending.value is staging.value
    assert ending.value.cause.args == ("append failed",)
    assert not handle.in_transaction()
    assert record.note == "committed"
