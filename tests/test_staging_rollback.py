"""Object-layer fault acceptance over a provider's public model operations.

The adapter simulates the agreed provider transition, not native journal I/O.
Engine/Shared's tests separately prove their actual stopped-writer recovery.
"""

import errno
from unittest.mock import patch
from uuid import uuid4

import pytest
from gyldan import ObjectHandle, current, instance_id, query
from gyldan_core import (
    CommitOutcomeUnknown,
    HandleEnum,
    NotAllowed,
    NotThere,
    StagingIOError,
)


class FaultHandle:
    def __init__(self, backend):
        self.backend = backend
        self.failed = None
        self.base = None
        self.remaining = None
        self.recovering = False
        self.recovery_error = None
        self.cleanup_error = None
        self.recoveries = 0
        self.ends = 0
        self.attempts = []
        self.fail_begin = False

    def __getattr__(self, name):
        view = self.base if self.failed is not None else self.backend
        return getattr(view, name)

    def is_fixed(self):
        return self.backend.is_fixed()

    def start_transaction(self):
        if self.failed is not None:
            raise NotAllowed("transaction_open")
        if self.recovering:
            if self.recovery_error is not None:
                raise self.recovery_error
            self.recoveries += 1
            self.recovering = False
        self.backend.start_transaction()
        self.base = self.backend.snapshot(committed=True)
        self.attempts.append(str(uuid4()))
        if self.fail_begin:
            self.fail_begin = False
            self.remaining = 1
            self._stage(lambda: None)

    def in_transaction(self):
        return self.failed is not None or self.backend.in_transaction()

    def _stage(self, operation, *args):
        if self.failed is not None:
            raise self.failed
        if self.remaining is not None:
            self.remaining -= 1
            if self.remaining == 0:
                self.remaining = None
                self.failed = StagingIOError(
                    OSError(errno.ENOSPC, "append failed", "journal"),
                    self.backend.get_version().layers[0].handle_uuid,
                    self.attempts[-1],
                )
                # Public rollback removes all prior edits. Reads of this failed
                # attempt stay pinned to its captured start, even if a parent moves.
                self.backend.rollback()
                raise self.failed
        return operation(*args)

    def get_instance(self, identity):
        target = self.base if self.failed is not None else self.backend
        return FaultInstance(self, target.get_instance(identity))

    def commit(self):
        self._end()
        return self.backend.commit()

    def rollback(self):
        self._end()
        return self.backend.rollback()

    def _end(self):
        if self.failed is not None:
            error, self.failed = self.failed, None
            self.recovering = True
            self.ends += 1
            if self.cleanup_error is not None:
                raise self.cleanup_error
            raise error


class FaultInstance:
    def __init__(self, handle, backend):
        self.handle, self.backend = handle, backend

    def __getattr__(self, name):
        value = getattr(self.backend, name)
        if name in {"set_keyed_property", "remove_property", "remove_keyed_property"}:
            return lambda *args: self.handle._stage(value, *args)
        return value

    def get_concept_builder(self, name):
        return FaultBuilder(self.handle, self.backend.get_concept_builder(name))


class FaultBuilder:
    def __init__(self, handle, backend):
        self.handle, self.backend = handle, backend

    def __getattr__(self, name):
        return getattr(self.backend, name)

    def build(self):
        return self.handle._stage(self.backend.build)


def objects(world):
    _, root, _, book, dune, _, _, frank, jane = world
    provider = FaultHandle(root)
    h = ObjectHandle(provider)
    return (
        provider,
        h,
        h.get(instance_id(book)),
        h.get(instance_id(dune)),
        h.get(instance_id(frank)),
        h.get(instance_id(jane)),
    )


def test_caught_query_flush_rolls_back_all_objects_and_retained_collection_views(world):
    provider, h, book, dune, frank, jane = objects(world)
    before = h.get_version()
    title = book.properties["title"]
    with pytest.raises(StagingIOError) as ended:  # noqa: SIM117 -- keep the failure scope visually separate
        with h.transaction() as transaction:
            tags, ratings, editors = dune.tags, dune.ratings, dune.editors
            dune.title, dune.author = "accepted", jane
            tags.append("accepted")
            ratings[True] = 1
            editors.append(jane)
            title.default = "tentative default"
            ghost = h.create("Book", title="Ghost")
            assert list(query(type(dune)))
            captured = provider.snapshot()
            dune.title = "failed"
            provider.remaining = 1
            with pytest.raises(StagingIOError) as initial:
                list(query(type(dune)))
            assert dune.title == "Dune" and dune.author is frank
            assert dune.pages == 412  # deliberately cold until failure
            assert title.default == "untitled"
            assert list(tags) == ["sf", "classic"]
            assert not ratings and not editors
            assert current(dune).title == "Dune"
            assert h.get_version() == before and provider.in_transaction()
            for operation in (
                lambda: setattr(dune, "title", "no"),
                lambda: tags.append("no"),
            ):
                with pytest.raises(StagingIOError) as blocked:
                    operation()
                assert blocked.value is initial.value
            with pytest.raises(NotAllowed, match="transaction_open"), h.transaction():
                pass
            with pytest.raises(NotThere):
                _ = ghost.title
            with pytest.raises(NotThere):
                h.get(instance_id(ghost))
            assert (
                captured.get_instance(instance_id(ghost)).get_property("title").value
                == "Ghost"
            )
    assert ended.value is initial.value
    assert not transaction.active and not provider.in_transaction()
    assert transaction.change_number is None and provider.ends == 1
    with pytest.raises(NotAllowed, match="no_transaction"):
        tags.append("outside")
    assert h.get(instance_id(dune)) is dune
    with h.transaction():
        tags.append("retry")
        ratings[1.0] = 2
        editors.append(frank)
        dune.title = "retry"
    assert dune.title == "retry" and dune.tags == ("sf", "classic", "retry")
    assert dune.ratings[1.0] == 2 and dune.editors == (frank,)
    assert len(set(provider.attempts)) == 2 and provider.recoveries == 1
    assert h.get_version().layers[0].change_number == before.layers[0].change_number + 1


@pytest.mark.parametrize("caught", [False, True])
def test_builder_failure_discards_earlier_local_and_created_objects(world, caught):
    provider, h, _, dune, _, _ = objects(world)
    with pytest.raises(StagingIOError) as ended, h.transaction():
        dune.title = "pending"
        ghost = h.create("Book", title="earlier creation")
        provider.remaining = 1
        if caught:
            with pytest.raises(StagingIOError):
                h.create("Book", title="failed creation")
            assert dune.title == "Dune"
            with pytest.raises(NotThere):
                _ = ghost.title
        else:
            h.create("Book", title="failed creation")
    assert ended.value.known_noncommit and provider.ends == 1
    assert dune.title == "Dune"
    with h.transaction():
        dune.title = "retry"
    assert dune.title == "retry"


def test_failure_at_exit_and_secondary_cleanup_keep_original_cause(world):
    provider, h, _, dune, _, _ = objects(world)
    provider.remaining = 1
    provider.cleanup_error = RuntimeError("cleanup failed after end")
    with pytest.raises(StagingIOError) as ended, h.transaction():
        dune.title = "discard"
    assert ended.value.errno == errno.ENOSPC
    assert "cleanup failed after end" in " ".join(ended.value.__notes__)
    assert dune.title == "Dune" and not provider.in_transaction()
    with h.transaction():
        dune.title = "retry"
    assert dune.title == "retry"


def test_recovery_refusal_is_retryable_without_restarting_session(world):
    provider, h, _, dune, _, _ = objects(world)
    provider.remaining = 1
    with pytest.raises(StagingIOError), h.transaction():
        dune.title = "discard"
    provider.recovery_error = OSError(errno.EIO, "recovery unavailable")
    with pytest.raises(OSError, match="recovery unavailable"), h.transaction():
        pass
    assert len(provider.attempts) == 1 and not provider.in_transaction()
    provider.recovery_error = None
    with h.transaction():
        dune.title = "retry"
    assert dune.title == "retry" and len(provider.attempts) == 2


def test_other_unit_transaction_and_its_wrappers_are_unaffected(world):
    provider, h, _, dune, _, _ = objects(world)
    child = h.create_handle(HandleEnum.OVERLAY)
    own = child.get(instance_id(dune))
    with child.transaction():
        own.title = "child pending"
        assert list(query(type(own)))  # genuinely staged before the failure
        provider.remaining = 1
        with pytest.raises(StagingIOError), h.transaction():
            dune.title = "failed root"
        assert own.title == "child pending" and child._backend.in_transaction()
    assert dune.title == "Dune" and own.title == "child pending"


def test_body_exception_after_caught_flush_still_reports_staging_failure(world):
    provider, h, _, dune, _, _ = objects(world)
    with pytest.raises(StagingIOError), h.transaction():
        dune.title = "discard"
        provider.remaining = 1
        with pytest.raises(StagingIOError):
            list(query(type(dune)))
        raise ValueError("later body error")
    assert dune.title == "Dune" and provider.ends == 1


def test_collection_views_refuse_reads_after_explicit_storage_close(world):
    store = world[0]
    provider, h, _, dune, _, _ = objects(world)
    with pytest.raises(NotAllowed, match="storage_closed"), h.transaction():
        tags = dune.tags
        dune.title = "discard"
        provider.remaining = 1
        with pytest.raises(StagingIOError):
            list(query(type(dune)))
        store.close()
    with pytest.raises(NotAllowed):
        len(tags)


def test_failed_begin_is_ended_even_though_context_entry_never_returns(world):
    provider, h, _, dune, _, _ = objects(world)
    provider.fail_begin = True
    with pytest.raises(StagingIOError), h.transaction():
        pytest.fail("failed begin entered its body")
    assert provider.ends == 1 and not provider.in_transaction()
    assert dune.title == "Dune"
    with h.transaction():
        dune.title = "retry"
    assert dune.title == "retry" and provider.recoveries == 1


def test_caught_read_io_error_does_not_trigger_staging_rollback(world):
    provider, h, _, dune, _, _ = objects(world)
    with h.transaction():
        dune.title = "keep"
        with (
            patch.object(provider.backend, "find", side_effect=OSError("read failed")),
            pytest.raises(OSError, match="read failed"),
        ):
            list(query(type(dune)).where(query(type(dune)).title == "keep"))
        assert dune.title == "keep"
    assert dune.title == "keep" and provider.ends == 0 and provider.recoveries == 0


def test_unknown_commit_outcome_still_retains_pending_objects_and_refuses_retry(world):
    provider, h, _, dune, _, _ = objects(world)
    error = CommitOutcomeUnknown(
        "unknown", h.get_version().layers[0].handle_uuid, str(uuid4())
    )
    with (
        patch.object(type(provider.backend), "_prepare_publication", side_effect=error),
        pytest.raises(CommitOutcomeUnknown) as reported,
        h.transaction(),
    ):
        dune.title = "retained"
        tags = dune.tags
        tags.append("retained")
    assert reported.value is error and dune.title == "retained"
    assert list(tags) == ["sf", "classic", "retained"]
    assert dune.pages == 412
    with pytest.raises(NotAllowed, match="stale_after_io_failure"), h.transaction():
        pass
    assert provider.ends == 0 and provider.recoveries == 0
