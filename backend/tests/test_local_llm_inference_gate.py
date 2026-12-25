"""
Deterministic tests for the shared local-LLM capacity gate (SEC-05a).

All concurrency coordination uses threading Events/Barriers and explicit
joins. No real model, customer database, or SQL execution is involved.
"""

import contextvars
import threading

import pytest

from app.core.config import settings
from app.model.loader import (
    local_llm_capacity_slot,
    reset_inference_gate,
)
from app.services import question_understanding_service as understanding_service
from app.services import sql_generation_service as generation_service

BUSY_MESSAGE = "The local model is busy. Please try again shortly."


class ActiveTracker:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.calls = 0

    def enter(self):
        with self.lock:
            self.active += 1
            self.calls += 1
            if self.active > self.max_active:
                self.max_active = self.active

    def leave(self):
        with self.lock:
            self.active -= 1


class BlockingModel:
    def __init__(self, tracker, started, release, *, error=None):
        self.tracker = tracker
        self.started = started
        self.release = release
        self.error = error

    def invoke(self, messages, **kwargs):
        self.tracker.enter()
        try:
            self.started.set()
            if not self.release.wait(timeout=5):
                raise AssertionError("fake model was not released in time")
            if self.error is not None:
                raise self.error
            return "ok"
        finally:
            self.tracker.leave()


class ImmediateModel:
    def __init__(self, tracker):
        self.tracker = tracker

    def invoke(self, messages, **kwargs):
        self.tracker.enter()
        try:
            return "ok"
        finally:
            self.tracker.leave()


class FailingModel:
    def __init__(self):
        self.calls = 0

    def invoke(self, messages, **kwargs):
        self.calls += 1
        raise RuntimeError("internal model failure details")


def _call_direct(service, model):
    if service == "understanding":
        return understanding_service._invoke_model(model, [])
    return generation_service._invoke_model(model, [])


def _assert_busy_error(exc, service):
    if service == "understanding":
        assert isinstance(
            exc, understanding_service.QuestionUnderstandingUnavailableError
        )
    else:
        assert isinstance(exc, generation_service._ModelUnavailable)
    assert str(exc) == BUSY_MESSAGE


def _start_thread(target):
    outcome = {}

    def runner():
        try:
            outcome["value"] = target()
        except BaseException as exc:  # noqa: BLE001 - test captures worker error
            outcome["error"] = exc

    thread = threading.Thread(target=runner)
    thread.start()
    return thread, outcome


def _join(thread):
    thread.join(timeout=5)
    assert not thread.is_alive(), "worker thread did not finish (possible deadlock)"


@pytest.fixture
def configure_gate(monkeypatch):
    def configure(*, capacity=1, timeout=0.05):
        monkeypatch.setattr(settings, "LOCAL_LLM_MAX_CONCURRENCY", capacity)
        monkeypatch.setattr(
            settings,
            "LOCAL_LLM_INFERENCE_ACQUIRE_TIMEOUT_SECONDS",
            timeout,
        )
        reset_inference_gate()

    yield configure
    reset_inference_gate()


@pytest.mark.parametrize("capacity", [1, 2])
def test_direct_service_calls_share_one_gate_at_capacity(
    configure_gate, capacity
):
    configure_gate(capacity=capacity, timeout=0.05)
    tracker = ActiveTracker()
    release = threading.Event()
    started_events = []
    threads = []
    outcomes = []

    for index in range(capacity):
        service = "understanding" if index % 2 == 0 else "sql"
        started = threading.Event()
        started_events.append(started)
        model = BlockingModel(tracker, started, release)
        thread, outcome = _start_thread(
            lambda s=service, m=model: _call_direct(s, m)
        )
        threads.append(thread)
        outcomes.append(outcome)

    for started in started_events:
        assert started.wait(timeout=5)

    assert tracker.calls == capacity
    assert tracker.active == capacity
    assert tracker.max_active == capacity

    extra_service = "understanding" if capacity == 1 else "sql"
    extra_started = threading.Event()
    extra_model = BlockingModel(tracker, extra_started, release)
    extra_thread, extra_outcome = _start_thread(
        lambda s=extra_service, m=extra_model: _call_direct(s, m)
    )
    _join(extra_thread)

    assert "error" in extra_outcome
    _assert_busy_error(extra_outcome["error"], extra_service)
    assert not extra_started.is_set()
    assert tracker.calls == capacity
    assert tracker.max_active == capacity

    release.set()
    for thread in threads:
        _join(thread)
    for outcome in outcomes:
        assert "error" not in outcome
        assert outcome["value"] == "ok"
    assert tracker.active == 0


@pytest.mark.parametrize("capacity", [1, 2])
def test_nested_route_service_calls_reuse_slot_without_releasing_outer(
    configure_gate, capacity
):
    configure_gate(capacity=capacity, timeout=0.05)
    tracker = ActiveTracker()

    with local_llm_capacity_slot():
        # Sequential nested service calls must reuse the route's slot and
        # therefore must not deadlock even at capacity 1.
        assert _call_direct("understanding", ImmediateModel(tracker)) == "ok"
        assert _call_direct("sql", ImmediateModel(tracker)) == "ok"

        # Fill any remaining capacity with direct calls to prove the outer
        # route slot is still held and nested calls did not release it.
        release = threading.Event()
        blocker_threads = []
        blocker_outcomes = []
        blocker_started = []
        for _ in range(capacity - 1):
            started = threading.Event()
            model = BlockingModel(tracker, started, release)
            thread, outcome = _start_thread(
                lambda m=model: _call_direct("understanding", m)
            )
            blocker_threads.append(thread)
            blocker_outcomes.append(outcome)
            blocker_started.append(started)
        for started in blocker_started:
            assert started.wait(timeout=5)

        extra_started = threading.Event()
        extra_model = BlockingModel(tracker, extra_started, release)
        extra_thread, extra_outcome = _start_thread(
            lambda m=extra_model: _call_direct("sql", m)
        )
        _join(extra_thread)
        assert "error" in extra_outcome
        _assert_busy_error(extra_outcome["error"], "sql")
        assert not extra_started.is_set()

        release.set()
        for thread in blocker_threads:
            _join(thread)
        for outcome in blocker_outcomes:
            assert "error" not in outcome
            assert outcome["value"] == "ok"

    # After the outer route exits, all configured capacity is available.
    release_after = threading.Event()
    after_threads = []
    after_outcomes = []
    after_started = []
    for _ in range(capacity):
        started = threading.Event()
        model = BlockingModel(tracker, started, release_after)
        thread, outcome = _start_thread(
            lambda m=model: _call_direct("understanding", m)
        )
        after_threads.append(thread)
        after_outcomes.append(outcome)
        after_started.append(started)
    for started in after_started:
        assert started.wait(timeout=5)

    extra_after_started = threading.Event()
    extra_after_model = BlockingModel(tracker, extra_after_started, release_after)
    extra_after_thread, extra_after_outcome = _start_thread(
        lambda m=extra_after_model: _call_direct("sql", m)
    )
    _join(extra_after_thread)
    assert "error" in extra_after_outcome
    _assert_busy_error(extra_after_outcome["error"], "sql")
    assert not extra_after_started.is_set()

    release_after.set()
    for thread in after_threads:
        _join(thread)
    for outcome in after_outcomes:
        assert "error" not in outcome
        assert outcome["value"] == "ok"
    assert tracker.active == 0


@pytest.mark.parametrize("capacity", [1, 2])
def test_owner_thread_identity_prevents_cross_thread_token_reuse(
    configure_gate, capacity
):
    configure_gate(capacity=capacity, timeout=0.05)
    tracker = ActiveTracker()

    with local_llm_capacity_slot():
        context = contextvars.copy_context()
        started = threading.Event()
        release = threading.Event()
        model = BlockingModel(tracker, started, release)
        copied_thread, copied_outcome = _start_thread(
            lambda: context.run(_call_direct, "understanding", model)
        )

        if capacity == 1:
            # Main thread owns the only slot. The copied context token belongs
            # to another thread and must not be reused.
            _join(copied_thread)
            assert "error" in copied_outcome
            _assert_busy_error(copied_outcome["error"], "understanding")
            assert not started.is_set()
        else:
            # The copied context must acquire its own second slot; if it
            # reused the main thread's token, the following probe would fit.
            assert started.wait(timeout=5)
            probe_started = threading.Event()
            probe_model = BlockingModel(tracker, probe_started, release)
            probe_thread, probe_outcome = _start_thread(
                lambda: _call_direct("sql", probe_model)
            )
            _join(probe_thread)
            assert "error" in probe_outcome
            _assert_busy_error(probe_outcome["error"], "sql")
            assert not probe_started.is_set()

            release.set()
            _join(copied_thread)
            assert "error" not in copied_outcome
            assert copied_outcome["value"] == "ok"

            # The copied thread released its own slot; the main reservation
            # still owns one, leaving exactly one slot available to another
            # thread without a context token.
            available_thread, available_outcome = _start_thread(
                lambda: _call_direct("sql", ImmediateModel(tracker))
            )
            _join(available_thread)
            assert "error" not in available_outcome
            assert available_outcome["value"] == "ok"

        if capacity == 1:
            probe_thread, probe_outcome = _start_thread(
                lambda: _call_direct("sql", ImmediateModel(tracker))
            )
            _join(probe_thread)
            assert "error" in probe_outcome
            _assert_busy_error(probe_outcome["error"], "sql")

    # Leaving the outer context releases the main reservation.
    probe_thread, probe_outcome = _start_thread(
        lambda: _call_direct("sql", ImmediateModel(tracker))
    )
    _join(probe_thread)
    assert "error" not in probe_outcome
    assert probe_outcome["value"] == "ok"
    assert tracker.active == 0


@pytest.mark.parametrize("capacity", [1, 2])
def test_route_reservation_cannot_be_starved_by_direct_calls(
    configure_gate, capacity
):
    configure_gate(capacity=capacity, timeout=0.05)
    tracker = ActiveTracker()
    reserved = threading.Event()
    proceed = threading.Event()

    def route_turn():
        with local_llm_capacity_slot():
            reserved.set()
            if not proceed.wait(timeout=5):
                raise AssertionError("route was not allowed to proceed")
            return _call_direct("understanding", ImmediateModel(tracker))

    route_thread, route_outcome = _start_thread(route_turn)
    assert reserved.wait(timeout=5)

    # Direct calls may consume only the remaining capacity.
    release = threading.Event()
    direct_threads = []
    direct_outcomes = []
    direct_started = []
    for _ in range(capacity - 1):
        started = threading.Event()
        model = BlockingModel(tracker, started, release)
        thread, outcome = _start_thread(
            lambda m=model: _call_direct("sql", m)
        )
        direct_threads.append(thread)
        direct_outcomes.append(outcome)
        direct_started.append(started)
    for started in direct_started:
        assert started.wait(timeout=5)

    busy_started = threading.Event()
    busy_model = BlockingModel(tracker, busy_started, release)
    busy_thread, busy_outcome = _start_thread(
        lambda m=busy_model: _call_direct("sql", m)
    )
    _join(busy_thread)
    assert "error" in busy_outcome
    _assert_busy_error(busy_outcome["error"], "sql")
    assert not busy_started.is_set()

    # The already-reserved route can still reach the model immediately.
    proceed.set()
    _join(route_thread)
    assert "error" not in route_outcome
    assert route_outcome["value"] == "ok"
    if capacity == 2:
        assert tracker.max_active == 2

    release.set()
    for thread in direct_threads:
        _join(thread)
    for outcome in direct_outcomes:
        assert "error" not in outcome
        assert outcome["value"] == "ok"
    assert tracker.active == 0


def test_direct_service_exception_releases_slot_for_both_services(
    configure_gate,
):
    configure_gate(capacity=1, timeout=0.05)

    for service in ("understanding", "sql"):
        model = FailingModel()
        with pytest.raises(Exception) as excinfo:
            _call_direct(service, model)
        assert model.calls == 1
        assert "internal model failure details" not in str(excinfo.value)

        # The slot must be immediately available again.
        with local_llm_capacity_slot():
            pass


def test_nested_service_exception_does_not_release_outer_route_slot(
    configure_gate,
):
    configure_gate(capacity=1, timeout=0.05)
    tracker = ActiveTracker()

    with local_llm_capacity_slot():
        with pytest.raises(
            understanding_service.QuestionUnderstandingUnavailableError
        ):
            _call_direct("understanding", FailingModel())

        probe_thread, probe_outcome = _start_thread(
            lambda: _call_direct("sql", ImmediateModel(tracker))
        )
        _join(probe_thread)
        assert "error" in probe_outcome
        _assert_busy_error(probe_outcome["error"], "sql")

    # Outer exit releases the slot even after the inner failure.
    assert _call_direct("sql", ImmediateModel(tracker)) == "ok"


def test_outer_slot_releases_when_body_raises(configure_gate):
    configure_gate(capacity=1, timeout=0.05)

    with pytest.raises(RuntimeError):
        with local_llm_capacity_slot():
            raise RuntimeError("route failed")

    # Re-acquisition succeeds only if the failed context released its slot.
    tracker = ActiveTracker()
    with local_llm_capacity_slot():
        probe_thread, probe_outcome = _start_thread(
            lambda: _call_direct("understanding", ImmediateModel(tracker))
        )
        _join(probe_thread)
        assert "error" in probe_outcome
        _assert_busy_error(probe_outcome["error"], "understanding")
        assert tracker.calls == 0

    assert _call_direct("sql", ImmediateModel(tracker)) == "ok"


@pytest.mark.parametrize("capacity", [1, 2])
def test_no_deadlock_or_permit_leak_at_capacity(configure_gate, capacity):
    configure_gate(capacity=capacity, timeout=0.05)

    for _round in range(2):
        barrier = threading.Barrier(capacity, timeout=5)
        release = threading.Event()
        holding_events = [threading.Event() for _ in range(capacity)]
        threads = []
        outcomes = []

        def holder(holding):
            with local_llm_capacity_slot():
                barrier.wait()
                holding.set()
                if not release.wait(timeout=5):
                    raise AssertionError("holder was not released in time")

        for holding in holding_events:
            thread, outcome = _start_thread(lambda h=holding: holder(h))
            threads.append(thread)
            outcomes.append(outcome)

        for holding in holding_events:
            assert holding.wait(timeout=5)

        tracker = ActiveTracker()
        extra_thread, extra_outcome = _start_thread(
            lambda: _call_direct("understanding", ImmediateModel(tracker))
        )
        _join(extra_thread)
        assert "error" in extra_outcome
        _assert_busy_error(extra_outcome["error"], "understanding")
        assert tracker.calls == 0

        release.set()
        for thread in threads:
            _join(thread)
        for outcome in outcomes:
            assert "error" not in outcome
