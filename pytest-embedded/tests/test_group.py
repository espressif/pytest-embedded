import contextlib
import copy
import logging
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from pytest_embedded import DutGroup, DutGroupMemberError
from pytest_embedded.utils import to_list


class _DummyDut:
    def __init__(self, label: str):
        self.label = label
        self.calls: list[tuple] = []

    def ping(self, value: str, *, suffix: str = '') -> str:
        self.calls.append((value, suffix))
        return f'{self.label}:{value}{suffix}'

    def expect(self, pattern, **kwargs):
        self.calls.append(('expect', pattern, kwargs))
        if isinstance(pattern, list) and kwargs.get('expect_all'):
            # Simulate Dut._pexpect_func mutating the list in place via pop()
            matched = []
            while pattern:
                time.sleep(0.01)
                matched.append(pattern.pop(0))
            return matched
        return (self.label, pattern, kwargs)

    def expect_exact(self, pattern, **kwargs):
        self.calls.append(('expect_exact', pattern, kwargs))
        if isinstance(pattern, list) and kwargs.get('expect_all'):
            matched = []
            while pattern:
                time.sleep(0.01)
                matched.append(pattern.pop(0))
            return matched
        return (self.label, pattern, kwargs)


# -- constructor, metadata, repr ---------------------------------------------


def test_init_requires_at_least_one_dut():
    with pytest.raises(ValueError, match='at least one DUT'):
        DutGroup()


def test_init_names_length_mismatch_raises():
    d0, d1 = _DummyDut('a'), _DummyDut('b')
    with pytest.raises(ValueError, match='names must have length 2'):
        DutGroup(d0, d1, names=('only-one',))
    with pytest.raises(ValueError, match='names must have length 2'):
        DutGroup(d0, d1, names=('a', 'b', 'c'))


def test_init_default_and_custom_metadata():
    d0, d1 = _DummyDut('a'), _DummyDut('b')

    g_default = DutGroup(d0, d1)
    assert g_default.names == ('dut-0', 'dut-1')
    assert g_default.group_name is None
    assert g_default.duts == (d0, d1)

    g_named = DutGroup(d0, d1, names=(0, 'client'), group_name='wifi')
    assert g_named.names == ('0', 'client')
    assert g_named.group_name == 'wifi'


def test_repr_with_and_without_group_name():
    d0, d1 = _DummyDut('a'), _DummyDut('b')

    r_plain = repr(DutGroup(d0, d1))
    assert r_plain.startswith("DutGroup(names=('dut-0', 'dut-1')")
    assert 'group_name=' not in r_plain

    r_named = repr(DutGroup(d0, d1, names=('ap', 'sta'), group_name='mesh'))
    assert "names=('ap', 'sta')" in r_named
    assert "group_name='mesh'" in r_named


# -- container & sequence protocol -------------------------------------------


def test_container_protocol_ergonomics():
    d0, d1, d2 = _DummyDut('a'), _DummyDut('b'), _DummyDut('c')
    group = DutGroup(d0, d1, d2)

    assert bool(group) is True
    assert len(group) == 3
    assert group[0] is d0
    assert group[-1] is d2
    assert group[0:2] == (d0, d1)
    assert d1 in group
    assert _DummyDut('other') not in group
    a, b, c = group
    assert (a, b, c) == (d0, d1, d2)
    assert list(reversed(group)) == [d2, d1, d0]


# -- single-DUT fast path (n == 1) -------------------------------------------


def test_single_dut_group_success_and_failure(caplog):
    d0 = _DummyDut('solo')
    group = DutGroup(d0, names=('only',), group_name='solo-grp')

    assert group.ping('hi', suffix='!') == ['solo:hi!']

    def boom():
        raise RuntimeError('kaboom')

    d0.boom = boom
    with caplog.at_level(logging.ERROR, logger='pytest_embedded.group'):
        with pytest.raises(DutGroupMemberError) as ei:
            group.boom()

    assert ei.value.member_index == 0
    assert ei.value.member_name == 'only'
    assert ei.value.group_name == 'solo-grp'
    assert isinstance(ei.value.__cause__, RuntimeError)
    assert 'during boom' in str(ei.value)
    assert any('solo-grp' in rec.message and 'only' in rec.message for rec in caplog.records)

    # Also verify error formatting when group_name is omitted
    unnamed = DutGroup(d0)
    with pytest.raises(DutGroupMemberError) as ei_unnamed:
        unnamed.boom()
    assert ei_unnamed.value.group_name is None
    assert ei_unnamed.value.member_name == 'dut-0'
    assert "DutGroup member 'dut-0' (index 0) failed during boom." in str(ei_unnamed.value)


@pytest.mark.parametrize('exc_cls', [KeyboardInterrupt, SystemExit])
def test_single_dut_base_exceptions_propagate_unwrapped(exc_cls):
    d0 = _DummyDut('solo')

    def abort():
        raise exc_cls()

    d0.abort = abort
    group = DutGroup(d0)
    with pytest.raises(exc_cls):
        group.abort()


# -- pattern validation & mutable list isolation -----------------------------


def test_expect_pattern_count_validation():
    group = DutGroup(_DummyDut('a'), _DummyDut('b'), _DummyDut('c'))

    with pytest.raises(ValueError, match=r'Expected 1 .* or 3 .* got 0'):
        group.expect()
    with pytest.raises(ValueError, match=r'Expected 1 .* or 3 .* got 0'):
        group.expect_exact()
    with pytest.raises(ValueError, match=r'Expected 1 .* or 3 .* got 2'):
        group.expect('p1', 'p2')
    with pytest.raises(ValueError, match=r'Expected 1 .* or 3 .* got 4'):
        group.expect_exact('p1', 'p2', 'p3', 'p4')
    with pytest.raises(TypeError, match='multiple values'):
        group.expect_exact('a', pattern='b')

    # pattern= keyword form works for both expect and expect_exact
    assert [r[1] for r in group.expect(pattern='re_pat')] == ['re_pat', 're_pat', 're_pat']
    assert [r[1] for r in group.expect_exact(pattern='lit_pat')] == ['lit_pat', 'lit_pat', 'lit_pat']


def test_expect_copies_list_patterns_for_thread_safety():
    d0, d1 = _DummyDut('a'), _DummyDut('b')
    group = DutGroup(d0, d1)

    shared = ['first', 'second', 'third']
    res_broadcast = group.expect_exact(shared, expect_all=True)
    assert res_broadcast == [['first', 'second', 'third'], ['first', 'second', 'third']]
    assert shared == ['first', 'second', 'third']

    # Passing the same list object for both per-DUT patterns must also be isolated
    res_per_dut = group.expect(shared, shared, expect_all=True)
    assert res_per_dut == [['first', 'second', 'third'], ['first', 'second', 'third']]
    assert shared == ['first', 'second', 'third']


# -- parallelism, ordering, early failure, BaseException ---------------------


def test_true_parallel_execution_via_barrier():
    barrier = threading.Barrier(2, timeout=2.0)

    class _SyncDut:
        def __init__(self, idx: int):
            self.idx = idx

        def rendezvous(self) -> int:
            barrier.wait()
            return self.idx

    group = DutGroup(_SyncDut(0), _SyncDut(1))
    # Would deadlock and time out if calls ran sequentially
    assert group.rendezvous() == [0, 1]


def test_out_of_order_completion_preserves_member_order():
    class _TimedDut:
        def __init__(self, delay: float, val: str):
            self.delay = delay
            self.val = val

        def work(self) -> str:
            time.sleep(self.delay)
            return self.val

    # Member 1 finishes before member 0, yet results must stay in [0, 1] order
    group = DutGroup(_TimedDut(0.25, 'slow-0'), _TimedDut(0.01, 'fast-1'))
    assert group.work() == ['slow-0', 'fast-1']


def test_exact_member_failure_attribution_and_early_return(caplog):
    release_slow = threading.Event()

    class _Member:
        def __init__(self, should_fail: bool):
            self.should_fail = should_fail

        def run(self) -> str:
            if self.should_fail:
                raise ValueError('bad state on member 1')
            release_slow.wait(timeout=5.0)
            return 'ok'

    group = DutGroup(_Member(False), _Member(True), names=('ap', 'client'), group_name='wifi')
    t0 = time.monotonic()
    try:
        with caplog.at_level(logging.ERROR, logger='pytest_embedded.group'):
            with pytest.raises(DutGroupMemberError) as ei:
                group.run()
        elapsed = time.monotonic() - t0
    finally:
        release_slow.set()

    assert elapsed < 1.5
    assert ei.value.member_index == 1
    assert ei.value.member_name == 'client'
    assert ei.value.group_name == 'wifi'
    assert isinstance(ei.value.__cause__, ValueError)
    assert 'during run' in str(ei.value)
    assert any('client' in rec.message and 'wifi' in rec.message for rec in caplog.records)


def test_multi_dut_system_exit_propagates_unwrapped():
    class _ExitDut:
        def __init__(self, should_exit: bool):
            self.should_exit = should_exit

        def go(self):
            if self.should_exit:
                raise SystemExit(7)
            return 'ok'

    group = DutGroup(_ExitDut(False), _ExitDut(True))
    with pytest.raises(SystemExit) as ei:
        group.go()
    assert ei.value.code == 7


def test_keyboard_interrupt_in_as_completed_shuts_down_without_waiting():
    release = threading.Event()

    class _SlowDut:
        def wait(self):
            release.wait(timeout=5.0)
            return 'done'

    group = DutGroup(_SlowDut(), _SlowDut())
    t0 = time.monotonic()
    try:
        with patch('pytest_embedded.group.as_completed', side_effect=KeyboardInterrupt):
            with pytest.raises(KeyboardInterrupt):
                group.wait()
        elapsed = time.monotonic() - t0
    finally:
        release.set()

    # Must NOT block in executor.shutdown(wait=True)
    assert elapsed < 1.5


# -- __getattr__ proxy edge cases --------------------------------------------


def test_getattr_missing_attribute_raises():
    d0 = SimpleNamespace(only_on_zero=123)
    d1 = SimpleNamespace()
    group = DutGroup(d0, d1)

    with pytest.raises(AttributeError, match="has no attribute 'nonexistent'"):
        _ = group.nonexistent

    with pytest.raises(AttributeError, match="has no attribute 'only_on_zero'"):
        _ = group.only_on_zero


def test_getattr_mixed_callable_and_non_callable_returns_list():
    fn = lambda: 1  # noqa: E731
    d0 = SimpleNamespace(attr=fn)
    d1 = SimpleNamespace(attr='not-callable')
    group = DutGroup(d0, d1)

    res = group.attr
    assert res == [fn, 'not-callable']


def test_getattr_dunder_guard_and_copy_safety():
    m0, m1 = MagicMock(), MagicMock()
    group = DutGroup(m0, m1)

    assert getattr(group, '__wrapped__', None) is None
    assert not hasattr(group, '__deepcopy__')
    assert not hasattr(group, '__pytest_wrapped__')

    # copy.copy uses __new__ + __setstate__ lookup before _duts exists; must not recurse
    shallow = copy.copy(group)
    assert isinstance(shallow, DutGroup)
    assert shallow.duts == (m0, m1)

    # Uninitialized DutGroup instance must raise AttributeError, never RecursionError
    uninit = DutGroup.__new__(DutGroup)
    with pytest.raises(AttributeError):
        _ = uninit.__setstate__


# -- context manager proxy ---------------------------------------------------


def test_context_manager_proxy_enters_and_exits_all_members():
    events: list[str] = []

    class _MuteDut:
        def __init__(self, label: str):
            self.label = label
            self.muted = False

        @contextlib.contextmanager
        def muted_echo(self):
            was_muted = self.muted
            self.muted = True
            events.append(f'enter:{self.label}')
            try:
                yield f'token:{self.label}'
            finally:
                if not was_muted:
                    self.muted = False
                events.append(f'exit:{self.label}')

    d0, d1 = _MuteDut('a'), _MuteDut('b')
    group = DutGroup(d0, d1)

    cm = group.muted_echo()
    assert isinstance(cm, list)
    assert len(cm) == 2
    assert not d0.muted and not d1.muted

    with cm as tokens:
        assert tokens == ['token:a', 'token:b']
        assert d0.muted and d1.muted
        # Nested context manager works cleanly too (mirrors nested muted_echo)
        with group.muted_echo():
            assert d0.muted and d1.muted
        assert d0.muted and d1.muted

    assert not d0.muted and not d1.muted
    assert events == [
        'enter:a',
        'enter:b',
        'enter:a',
        'enter:b',
        'exit:b',
        'exit:a',
        'exit:b',
        'exit:a',
    ]


def test_context_manager_proxy_exits_all_on_body_exception():
    exited: list[str] = []

    class _CtxDut:
        def __init__(self, label: str):
            self.label = label

        @contextlib.contextmanager
        def scope(self):
            try:
                yield self.label
            finally:
                exited.append(self.label)

    group = DutGroup(_CtxDut('a'), _CtxDut('b'))
    with pytest.raises(RuntimeError, match='body boom'):
        with group.scope():
            raise RuntimeError('body boom')

    assert exited == ['b', 'a']


def test_context_manager_proxy_partial_enter_failure_unwinds_entered():
    events: list[str] = []

    class _FlakyCtxDut:
        def __init__(self, label: str, *, fail_enter: bool = False):
            self.label = label
            self.fail_enter = fail_enter

        @contextlib.contextmanager
        def scope(self):
            events.append(f'enter:{self.label}')
            if self.fail_enter:
                raise RuntimeError(f'enter failed on {self.label}')
            try:
                yield self.label
            finally:
                events.append(f'exit:{self.label}')

    group = DutGroup(
        _FlakyCtxDut('a'),
        _FlakyCtxDut('b', fail_enter=True),
        _FlakyCtxDut('c'),
        names=('ap', 'sta', 'sniffer'),
        group_name='mesh',
    )

    with pytest.raises(DutGroupMemberError) as ei:
        with group.scope():
            pytest.fail('body must not run when __enter__ fails')

    assert ei.value.member_index == 1
    assert ei.value.member_name == 'sta'
    assert ei.value.group_name == 'mesh'
    assert isinstance(ei.value.__cause__, RuntimeError)
    assert 'during scope' in str(ei.value)
    # Member 0 was unwound, member 2 was never entered
    assert events == ['enter:a', 'enter:b', 'exit:a']


def test_context_manager_proxy_keyboard_interrupt_in_enter_unwinds():
    events: list[str] = []

    class _InterruptCtxDut:
        def __init__(self, label: str, *, interrupt: bool = False):
            self.label = label
            self.interrupt = interrupt

        @contextlib.contextmanager
        def scope(self):
            events.append(f'enter:{self.label}')
            if self.interrupt:
                raise KeyboardInterrupt()
            try:
                yield
            finally:
                events.append(f'exit:{self.label}')

    group = DutGroup(_InterruptCtxDut('a'), _InterruptCtxDut('b', interrupt=True))
    with pytest.raises(KeyboardInterrupt):
        with group.scope():
            pass

    assert events == ['enter:a', 'enter:b', 'exit:a']


def test_context_manager_proxy_exception_suppression_and_reentrant():
    class _SuppressingCm:
        def __init__(self, suppress: bool):
            self.suppress = suppress
            self.depth = 0
            self.max_depth = 0

        def __enter__(self):
            self.depth += 1
            self.max_depth = max(self.max_depth, self.depth)
            return self.depth

        def __exit__(self, exc_type, exc_val, exc_tb):
            self.depth -= 1
            return self.suppress and exc_type is ValueError

    cm0, cm1 = _SuppressingCm(False), _SuppressingCm(True)
    group = DutGroup(SimpleNamespace(get_cm=lambda: cm0), SimpleNamespace(get_cm=lambda: cm1))

    combined = group.get_cm()
    with combined as d1:
        assert d1 == [1, 1]
        with combined as d2:
            assert d2 == [2, 2]
            raise ValueError('suppressed by member 1')
        assert cm0.depth == 1 and cm1.depth == 1

    assert cm0.depth == 0 and cm1.depth == 0
    assert cm0.max_depth == 2 and cm1.max_depth == 2


def test_context_manager_proxy_mixed_and_mock_compatibility():
    # Mixed context-manager and non-context-manager results stay a plain list
    d0 = SimpleNamespace(get=lambda: contextlib.nullcontext('ok'))
    d1 = SimpleNamespace(get=lambda: 'plain-value')
    mixed = DutGroup(d0, d1).get()
    assert type(mixed) is list
    assert not isinstance(mixed, contextlib.AbstractContextManager)

    # MagicMock methods return MagicMocks (which are context managers), yet remain lists
    m0, m1 = MagicMock(), MagicMock()
    res = DutGroup(m0, m1).some_method('x')
    assert isinstance(res, list)
    assert res == [m0.some_method.return_value, m1.some_method.return_value]


# -- to_list integration -----------------------------------------------------


def test_to_list_with_dutgroup():
    d0, d1 = _DummyDut('a'), _DummyDut('b')
    group = DutGroup(d0, d1)

    result = to_list(group)
    assert isinstance(result, list)
    assert result == [d0, d1]
    assert to_list(d0) == [d0]
    assert to_list((d0, d1)) == [d0, d1]
    assert to_list([d0, d1]) == [d0, d1]
    assert to_list([]) == []
