import os
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest


def test_help(testdir):
    result = testdir.runpytest('--help')

    result.stdout.fnmatch_lines(
        [
            'embedded:',
        ]
    )


def test_services(testdir):
    testdir.makepyfile("""
        import pytest
        import pexpect

        def class_names(services):
            return set([cls.__name__ for cls in services.classes.values()])

        @pytest.fixture
        def _classes(request):
            return request.param

        @pytest.mark.parametrize(
            'embedded_services,_classes', [
                ('serial', {'App', 'Serial', 'SerialDut'}),
                ('esp', {'App', 'EspSerial', 'SerialDut'}),
                ('idf', {'IdfApp', 'Dut'}),
                ('idf,serial', {'IdfApp', 'Serial', 'SerialDut'}),
                ('idf,esp', {'IdfApp', 'IdfSerial', 'IdfDut'}),
                ('idf,qemu', {'QemuApp', 'Qemu', 'QemuDut'}),
                ('idf,espemu', {'EspEmuApp', 'EspEmu', 'EspEmuSerial', 'EspEmuDut'}),
                ('arduino,esp', {'ArduinoApp', 'ArduinoSerial', 'SerialDut'}),
            ],
            indirect=True
        )
        def test_services(_fixture_classes_and_options, _classes):
            assert class_names(_fixture_classes_and_options) == _classes
    """)

    result = testdir.runpytest()

    result.assert_outcomes(passed=8)


def test_fixtures(testdir):
    testdir.makepyfile("""
        import os
        import pytest
        import pexpect
        import tempfile

        from pytest_embedded import Dut, DutGroup

        def test_fixtures_root_logdir(session_root_logdir):
            assert session_root_logdir == os.getcwd()
            assert session_root_logdir != tempfile.gettempdir()

        def test_fixtures_test_file_name(test_file_path, session_root_logdir):
            assert test_file_path.endswith('test_fixtures.py')
            assert test_file_path.startswith(session_root_logdir)

        def test_fixtures_test_case_name(test_case_name):
            assert test_case_name == 'test_fixtures_test_case_name'

        def test_fixtures_app(app):
            assert app.app_path.endswith('hello_world_esp32')

        def test_fixtures_dut(dut):
            assert isinstance(dut, Dut)
            assert not isinstance(dut, DutGroup)
            assert dut.app.app_path.endswith('hello_world_esp32')

        def test_fixture_redirect(pexpect_proc, dut, redirect):
            with redirect():
                print('redirect to pexpect_proc')

            pexpect_proc.expect('redirect')
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('redirect', timeout=1)
            dut.expect('to pexpect_proc')

            print('not been redirected')
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('not been redirected', timeout=1)
    """)

    result = testdir.runpytest(
        '-s',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32'),
        '--root-logdir',
        os.getcwd(),
    )

    result.assert_outcomes(passed=6)


def test_multi_dut(testdir):
    testdir.makepyfile("""
        import re
        import threading
        import time

        import pexpect
        import pytest

        from pytest_embedded import Dut, DutGroup, DutGroupMemberError

        # -- dut fixture returns DutGroup --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_dut_fixture_returns_dutgroup(dut):
            assert isinstance(dut, DutGroup), f'expected DutGroup, got {type(dut).__name__}'
            assert len(dut) == 2
            assert isinstance(dut[0], Dut)
            assert isinstance(dut[1], Dut)
            assert dut[0] is not dut[1]

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_dut_fixture_group_operations(dut):
            assert isinstance(dut, DutGroup)
            dut[0].write('[READY]')
            dut[1].write('[READY]')
            r = dut.expect_exact('[READY]', timeout=5)
            assert len(r) == 2

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_dut_fixture_group_write_broadcast(dut):
            assert isinstance(dut, DutGroup)
            dut.write('broadcast msg')
            r = dut.expect_exact('broadcast msg', timeout=5)
            assert len(r) == 2

        # -- container protocol --

        @pytest.mark.parametrize('count', [3], indirect=True)
        def test_multi_dut_container(dut):
            assert isinstance(dut, DutGroup)
            group = DutGroup(*dut)
            assert len(group) == 3
            assert group[0] is dut[0]
            assert group[2] is dut[2]
            assert group.duts == tuple(dut)
            assert list(group) == list(dut)
            assert group[-1] is dut[2]
            # also reachable via Dut class attribute
            group2 = Dut.DutGroup(dut[0], dut[1])
            assert len(group2) == 2

        # -- expect_exact: broadcast same pattern --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_exact_broadcast(dut):
            group = DutGroup(*dut)
            dut[0].write('[READY]')
            dut[1].write('[READY]')
            r = group.expect_exact('[READY]', timeout=5)
            assert len(r) == 2

        # -- expect: broadcast same regex --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_regex(dut):
            group = DutGroup(*dut)
            dut[0].write('id=42')
            dut[1].write('id=99')
            r = group.expect(re.compile(br'id=(\\d+)'), timeout=5)
            assert r[0].group(1) == b'42'
            assert r[1].group(1) == b'99'

        # -- keyword pattern= (aligned with Dut.expect / Dut.expect_exact) --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_exact_keyword_pattern(dut):
            group = DutGroup(*dut)
            dut[0].write('[READY]')
            dut[1].write('[READY]')
            r = group.expect_exact(pattern='[READY]', timeout=5)
            assert len(r) == 2

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_keyword_pattern(dut):
            group = DutGroup(*dut)
            dut[0].write('id=42')
            dut[1].write('id=99')
            r = group.expect(pattern=re.compile(br'id=(\\d+)'), timeout=5)
            assert r[0].group(1) == b'42'
            assert r[1].group(1) == b'99'

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_duplicate_pattern_raises(dut):
            group = DutGroup(*dut)
            with pytest.raises(TypeError, match='multiple values'):
                group.expect('a', pattern=re.compile(br'x'))

        # -- write: broadcast and verify --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_write_broadcast(dut):
            group = DutGroup(*dut)
            group.write('hello all')
            r = group.expect_exact('hello all', timeout=5)
            assert len(r) == 2

        # -- proxy forwards arbitrary Dut methods --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_proxy_method(dut):
            group = DutGroup(*dut)
            group.write('ping')
            r = group.expect_exact('ping', timeout=5)
            assert len(r) == 2
            assert all(v == b'ping' for v in r)

        # -- proxy returns list of non-callable attributes --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_proxy_attribute(dut):
            group = DutGroup(*dut)
            procs = group.pexpect_proc
            assert isinstance(procs, list)
            assert len(procs) == 2

        # -- per-DUT operations via indexing --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_per_dut_indexing(dut):
            group = DutGroup(*dut)
            group[0].write('[AP] ready')
            group[1].write('[CLIENT] ready')
            group[0].expect_exact('[AP] ready', timeout=5)
            group[1].expect_exact('[CLIENT] ready', timeout=5)

        # -- timeout --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_timeout(dut):
            group = DutGroup(*dut)
            dut[0].write('only one')
            with pytest.raises(DutGroupMemberError) as ei:
                group.expect_exact('never appears', timeout=1)
            assert isinstance(ei.value.__cause__, pexpect.TIMEOUT)
            assert ei.value.member_name in ('dut-0', 'dut-1')

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_timeout_named(dut):
            group = DutGroup(*dut, names=('ap', 'client'), group_name='wifi')
            dut[0].write('only one')
            with pytest.raises(DutGroupMemberError) as ei:
                group.expect_exact('never appears', timeout=1)
            assert ei.value.group_name == 'wifi'
            assert ei.value.member_name in ('ap', 'client')
            assert isinstance(ei.value.__cause__, pexpect.TIMEOUT)
            assert 'wifi' in str(ei.value)

        # -- parallel execution: wall time bounded --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_parallel(dut):
            group = DutGroup(*dut)
            def late():
                time.sleep(0.4)
                dut[0].write('marker')
                dut[1].write('marker')
            t = threading.Thread(target=late, daemon=True)
            t.start()
            try:
                t0 = time.monotonic()
                group.expect_exact('marker', timeout=3)
                assert time.monotonic() - t0 < 2.0
            finally:
                t.join(timeout=2)

        # -- expect_exact: per-DUT patterns --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_exact_per_dut(dut):
            group = DutGroup(*dut)
            dut[0].write('[AP] ready')
            dut[1].write('[CLIENT] ready')
            r = group.expect_exact('[AP] ready', '[CLIENT] ready', timeout=5)
            assert r[0] == b'[AP] ready'
            assert r[1] == b'[CLIENT] ready'

        # -- expect: per-DUT regex patterns --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_per_dut_regex(dut):
            group = DutGroup(*dut)
            dut[0].write('alpha=hello')
            dut[1].write('beta=world')
            r = group.expect(r'alpha=(\\w+)', r'beta=(\\w+)', timeout=5)
            assert r[0].group(1) == b'hello'
            assert r[1].group(1) == b'world'

        # -- expect_all with broadcast list pattern (no shared-list mutation race) --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_all_broadcast_list(dut):
            patterns = ['alpha', 'beta']
            dut[0].write('alpha\\nbeta\\n')
            dut[1].write('beta\\nalpha\\n')
            r = dut.expect_exact(patterns, expect_all=True, timeout=5)
            assert len(r) == 2
            assert set(r[0]) == {b'alpha', b'beta'}
            assert set(r[1]) == {b'alpha', b'beta'}
            assert patterns == ['alpha', 'beta']

        # -- not_matching triggers DutGroupMemberError on exact offending DUT --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_not_matching(dut):
            dut[0].write('OK\\n')
            dut[1].write('FATAL\\nOK\\n')
            with pytest.raises(DutGroupMemberError) as ei:
                dut.expect_exact('OK', not_matching='FATAL', timeout=5)
            assert ei.value.member_index == 1
            assert ei.value.member_name == 'dut-1'
            assert isinstance(ei.value.__cause__, ValueError)

        # -- return_what_before_match --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_expect_return_what_before_match(dut):
            dut[0].write('prefix0:END')
            dut[1].write('prefix1:END')
            r = dut.expect_exact(':END', return_what_before_match=True, timeout=5)
            assert b'prefix0' in r[0]
            assert b'prefix1' in r[1]

        # -- single-member timeout identifies exact failing DUT --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_single_member_timeout(dut):
            dut[0].write('GO')
            with pytest.raises(DutGroupMemberError) as ei:
                dut.expect_exact('GO', timeout=1)
            assert ei.value.member_index == 1
            assert ei.value.member_name == 'dut-1'
            assert isinstance(ei.value.__cause__, pexpect.TIMEOUT)

        # -- out-of-order completion preserves member order --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_out_of_order_results(dut):
            dut[1].write('val=1')
            def delayed_zero():
                time.sleep(0.3)
                dut[0].write('val=0')
            t = threading.Thread(target=delayed_zero, daemon=True)
            t.start()
            try:
                r = dut.expect(r'val=(\\d+)', timeout=5)
            finally:
                t.join(timeout=2)
            assert r[0].group(1) == b'0'
            assert r[1].group(1) == b'1'

        # -- multi-phase synchronization --

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_multi_phase(dut):
            group = DutGroup(*dut)
            group.write('phase1')
            group.expect_exact('phase1', timeout=5)
            group.write('phase2')
            group.expect_exact('phase2', timeout=5)
            group.write('done')
            group.expect_exact('done', timeout=5)
    """)

    result = testdir.runpytest('-s')
    result.assert_outcomes(passed=24)


def test_multi_dut_plugin_integrations(testdir):
    testdir.makeconftest("""
        import pytest
        from pytest_embedded import Dut, DutGroup
        from pytest_embedded.plugin import multi_dut_fixture, multi_dut_generator_fixture
        from pytest_embedded.unity import UnityCasesStashKey

        CLOSED_ITEMS = []

        class _Closable:
            def __init__(self, dut):
                self.dut = dut
                self.closed = False

            def close(self):
                self.closed = True
                CLOSED_ITEMS.append(self)

        @pytest.fixture
        @multi_dut_fixture
        def per_dut_helper(dut):
            assert isinstance(dut, Dut)
            return dut

        @pytest.fixture
        @multi_dut_generator_fixture
        def per_dut_gen(dut):
            assert isinstance(dut, Dut)
            return _Closable(dut)

        def _failing_wrapper(*items):
            raise RuntimeError('wrapper failed')

        @pytest.fixture
        @multi_dut_generator_fixture(result_wrapper=_failing_wrapper)
        def failing_wrapped_gen():
            return _Closable(None)

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_makereport(item, call):
            yield
            if call.when != 'call':
                return
            if item.name.startswith('test_dutgroup_expect_unity_test_output'):
                cases = item.stash[UnityCasesStashKey]
                assert [(c.name, c.result) for c in cases] == [
                    ('case_a', 'passed'),
                    ('case_b', 'passed'),
                ]
    """)
    testdir.makepyfile(
        test_integrations=r"""
        import inspect
        import pytest
        from pytest_embedded import DutGroup

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_downstream_multi_dut_fixtures_unpack_dutgroup(dut, per_dut_helper, per_dut_gen):
            assert isinstance(dut, DutGroup)
            assert per_dut_helper == (dut[0], dut[1])
            assert len(per_dut_gen) == 2
            assert per_dut_gen[0].dut is dut[0]
            assert per_dut_gen[1].dut is dut[1]

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_dutgroup_expect_unity_test_output(dut):
            out0 = inspect.cleandoc('''
                TEST(grp, case_a)a.c:1::PASS
                -------------------
                1 Tests 0 Failures 0 Ignored
                OK
            ''')
            out1 = inspect.cleandoc('''
                TEST(grp, case_b)b.c:2::PASS
                -------------------
                1 Tests 0 Failures 0 Ignored
                OK
            ''')
            dut[0].write(out0)
            dut[1].write(out1)
            dut.expect_unity_test_output(timeout=5)

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_unity_tester_returns_none_for_plain_dutgroup(dut, unity_tester):
            assert isinstance(dut, DutGroup)
            assert unity_tester is None

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_result_wrapper_failure_still_closes_items(request):
            import conftest

            before = len(conftest.CLOSED_ITEMS)
            with pytest.raises(RuntimeError, match='wrapper failed'):
                request.getfixturevalue('failing_wrapped_gen')
            assert len(conftest.CLOSED_ITEMS) - before == 2
        """,
        test_unity_mixin="""
        import sys
        import types
        import pytest
        from pytest_embedded import DutGroup

        class _FakeMixin:
            pass

        class _FakeDut(_FakeMixin):
            pass

        class _FakeCaseTester:
            def __init__(self, duts):
                self.duts = duts

        @pytest.fixture
        def dut(monkeypatch):
            fake_pkg = types.ModuleType('pytest_embedded_idf')
            fake_pkg.CaseTester = _FakeCaseTester
            fake_ut = types.ModuleType('pytest_embedded_idf.unity_tester')
            fake_ut.IdfUnityDutMixin = _FakeMixin
            monkeypatch.setitem(sys.modules, 'pytest_embedded_idf', fake_pkg)
            monkeypatch.setitem(sys.modules, 'pytest_embedded_idf.unity_tester', fake_ut)
            return DutGroup(_FakeDut(), _FakeDut())

        def test_unity_tester_accepts_dutgroup_with_mixin(dut, unity_tester):
            assert isinstance(unity_tester, _FakeCaseTester)
            assert unity_tester.duts == list(dut)
        """,
    )

    result = testdir.runpytest('-s', '--junitxml=report.xml')
    result.assert_outcomes(passed=5)

    cases = ET.parse('report.xml').getroot().findall('.//testcase')
    names = {c.get('name') for c in cases}
    assert {'case_a', 'case_b'}.issubset(names)


def test_multi_count_fixtures(testdir):
    testdir.makepyfile("""
        import pytest
        import pexpect

        def test_fixtures_test_file_name(test_file_path):
            assert test_file_path.endswith('test_multi_count_fixtures.py')

        def test_fixtures_test_case_name(test_case_name):
            assert test_case_name == 'test_fixtures_test_case_name'

        def test_fixtures_app(app):
            assert app[0]
            assert app[1]
            assert app[0].app_path.endswith('hello_world_esp32')
            assert app[1].app_path.endswith('hello_world_esp32c3')

        def test_fixtures_dut(dut):
            assert dut[0].app.app_path.endswith('hello_world_esp32')
            assert dut[1].app.app_path.endswith('hello_world_esp32c3')

        def test_fixture_redirect(dut, redirect):
            with redirect[1]():
                print('been redirected')
            dut[1].expect('been redirected')

            with pytest.raises(pexpect.TIMEOUT):
                dut[0].expect('been redirected', timeout=1)
    """)

    result = testdir.runpytest(
        '-s',
        '--count',
        2,
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}|{os.path.join(testdir.tmpdir, "hello_world_esp32c3")}',
    )

    result.assert_outcomes(passed=5)


def test_default_app_path(testdir):
    testdir.makepyfile(f"""
        import pytest
        import pexpect

        def test_default_app_path(app):
            assert app.app_path == r'{testdir.tmpdir}'
    """)

    result = testdir.runpytest()

    result.assert_outcomes(passed=1)


@pytest.mark.parametrize('enabled', [False, True])
@pytest.mark.parametrize('option', ['junit_path_relative_to_root', 'junit_app_path_relative_to_root'])
def test_junit_path_relative_to_root(testdir, enabled, option):
    root = Path(str(testdir.tmpdir))
    app_paths = [str(root / 'components' / 'app'), str(root.parent / (root.name + '-other') / 'app'), 'relative/app']
    testdir.makepyprojecttoml(f"""
        [tool.pytest.ini_options]
        {option} = {str(enabled).lower()}
        junit_family = "xunit1"
    """)
    testdir.makepyfile(f"""
        import pytest

        @pytest.mark.parametrize('app_path', {app_paths!r}, indirect=True)
        def test_app(app_path, request):
            assert app_path == request.node.callspec.params['app_path']
    """)

    result = testdir.runpytest('--junitxml=result.xml')
    result.assert_outcomes(passed=3)
    assert ('junit_app_path_relative_to_root is deprecated' in result.stdout.str()) == (
        option == 'junit_app_path_relative_to_root'
    )
    assert [case.get('app_path') for case in ET.parse(root / 'result.xml').iter('testcase')] == [
        'components/app' if enabled else app_paths[0],
        app_paths[1],
        app_paths[2],
    ]


@pytest.mark.parametrize('new, old', [(None, None), (False, True), (True, False)])
def test_junit_path_relative_to_root_overrides_legacy_option(testdir, new, old):
    root = Path(str(testdir.tmpdir))
    testdir.makepyprojecttoml(f"""
        [tool.pytest.ini_options]
        {f'junit_path_relative_to_root = {str(new).lower()}' if new is not None else ''}
        {f'junit_app_path_relative_to_root = {str(old).lower()}' if old is not None else ''}
        junit_family = "xunit1"
    """)
    testdir.makepyfile(f"""
        import pytest

        @pytest.mark.parametrize('app_path', [{str(root / 'components/app')!r}], indirect=True)
        def test_app(app_path):
            pass
    """)
    result = testdir.runpytest('--junitxml=result.xml')
    result.assert_outcomes(passed=1)
    assert ('junit_app_path_relative_to_root is deprecated and ignored' in result.stdout.str()) == (old is not None)
    assert next(ET.parse(root / 'result.xml').iter('testcase')).get('app_path') == (
        'components/app' if new else str(root / 'components/app')
    )


def test_junit_app_path_uses_overridden_rootdir(testdir):
    root = Path(str(testdir.tmpdir))
    (root / 'project').mkdir()
    testdir.makepyprojecttoml("""
        [tool.pytest.ini_options]
        junit_path_relative_to_root = true
        junit_family = "xunit1"
    """)
    testdir.makepyfile(f"""
        import pytest

        @pytest.mark.parametrize('app_path', [{str(root / 'project/components/app')!r}], indirect=True)
        def test_app(app_path):
            pass
    """)

    result = testdir.runpytest('--rootdir=project', '--junitxml=result.xml')
    result.assert_outcomes(passed=1)
    assert [case.get('app_path') for case in ET.parse(root / 'result.xml').iter('testcase')] == ['components/app']


@pytest.mark.parametrize('enabled', [False, True])
@pytest.mark.parametrize('option', ['junit_path_relative_to_root', 'junit_app_path_relative_to_root'])
def test_junit_unity_app_path_relative_to_root(testdir, monkeypatch, enabled, option):
    root = Path(str(testdir.tmpdir))
    monkeypatch.setenv('IDF_PATH', str(root))
    app_paths = [str(root / 'components' / 'app'), str(root.parent / (root.name + '-other') / 'app')]
    testdir.makepyprojecttoml(f"""
        [tool.pytest.ini_options]
        {option} = {str(enabled).lower()}
        junit_family = "xunit1"
    """)
    testdir.makepyfile(f"""
        import pytest

        @pytest.mark.parametrize('app_path', {app_paths!r}, indirect=True)
        def test_unity(dut, app_path):
            source_file = (
                '/IDF/components/app/main/test_console.c'
                if app_path == {app_paths[0]!r}
                else app_path + '/main/test_console.c'
            )
            dut.write(f'{{source_file}}:1:unity_case:PASS\\n-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n')
            dut.expect_unity_test_output()
    """)

    result = testdir.runpytest('--junitxml=result.xml')
    result.assert_outcomes(passed=2)
    assert sorted(
        (case.get('app_path'), case.get('file')) for case in ET.parse(root / 'result.xml').iter('testcase')
    ) == sorted(
        [
            (
                'components/app' if enabled else app_paths[0],
                'components/app/main/test_console.c' if enabled else '/IDF/components/app/main/test_console.c',
            ),
            (app_paths[1], app_paths[1] + '/main/test_console.c'),
        ]
    )


@pytest.mark.parametrize('enabled', [False, True])
def test_junit_unity_relative_source_file(testdir, enabled):
    root = Path(str(testdir.tmpdir))
    app = root / 'components/app'
    build = app / 'build'
    build.mkdir(parents=True)
    (app / 'main').mkdir()
    (app / 'main/test_psa_rsa.c').touch()
    outside = root.parent / (root.name + '-outside') / 'test_external.c'
    outside.parent.mkdir(exist_ok=True)
    outside.touch()
    outside_file = os.path.relpath(outside, build)
    testdir.makepyprojecttoml(f"""
        [tool.pytest.ini_options]
        junit_path_relative_to_root = {str(enabled).lower()}
        junit_family = "xunit1"
    """)
    testdir.makepyfile(f"""
        import pytest

        @pytest.mark.parametrize('app_path', [{str(app)!r}], indirect=True)
        def test_unity(dut):
            for source, name in [
                ('../main/test_psa_rsa.c', 'rsa'),
                ({outside_file!r}, 'external'),
                ('../main/missing.c', 'missing'),
            ]:
                dut.write(f'{{source}}:223:{{name}}:PASS\\n-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n')
                dut.expect_unity_test_output()
    """)

    result = testdir.runpytest('--root-logdir', str(root), '--junitxml=result.xml')
    result.assert_outcomes(passed=1)
    expected = {
        'rsa': 'components/app/main/test_psa_rsa.c' if enabled else '../main/test_psa_rsa.c',
        'external': outside_file,
        'missing': '../main/missing.c',
    }
    assert {case.get('name'): case.get('file') for case in ET.parse(root / 'result.xml').iter('testcase')} == expected
    assert {
        case.get('name'): case.get('file') for case in ET.parse(next(root.rglob('dut.xml'))).iter('testcase')
    } == expected


def test_junit_unity_case_name_with_path_separator(testdir):
    root = Path(str(testdir.tmpdir))
    testdir.makepyfile("""
        import pytest

        @pytest.mark.parametrize('app_path', [pytest.param('app', id='nested/app')], indirect=True)
        def test_unity(dut):
            dut.write('foo.c:1:unity_case:PASS\\n-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n')
            dut.expect_unity_test_output()
    """)

    result = testdir.runpytest('--junitxml=result.xml')
    result.assert_outcomes(passed=1)
    assert [case.get('name') for case in ET.parse(root / 'result.xml').iter('testcase')] == ['unity_case']


@pytest.mark.parametrize('second_path', ['inside', 'outside', 'repeat'])
def test_junit_multi_dut_unity_app_paths_relative_to_root(testdir, second_path):
    root = Path(str(testdir.tmpdir))
    first = str(root / 'components' / 'first')
    second = {
        'inside': str(root / 'components' / 'second'),
        'outside': str(root.parent / 'other-app'),
        'repeat': first,
    }[second_path]
    app_paths = [first, second]
    testdir.makepyprojecttoml("""
        [tool.pytest.ini_options]
        junit_path_relative_to_root = true
        junit_family = "xunit1"
    """)
    testdir.makepyfile(f"""
        import pytest

        @pytest.mark.parametrize('count', [2], indirect=True)
        @pytest.mark.parametrize('app_path', [{'|'.join(app_paths)!r}], indirect=True)
        def test_unity(dut):
            for device in dut:
                device.write('foo.c:1:unity_case:PASS\\n-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n')
                device.expect_unity_test_output()
    """)

    result = testdir.runpytest('--junitxml=result.xml')
    result.assert_outcomes(passed=1)
    assert [case.get('app_path') for case in ET.parse(root / 'result.xml').iter('testcase')] == [
        {
            'inside': 'components/first|components/second',
            'outside': f'components/first|{second}',
            'repeat': 'components/first',
        }[second_path]
    ]


def test_junit_multi_dut_relative_source_files(testdir):
    root = Path(str(testdir.tmpdir))
    apps = [root / 'components/first', root / 'components/second']
    for app, source in zip(apps, ('first', 'second')):
        (app / 'build').mkdir(parents=True)
        (app / 'main').mkdir()
        (app / f'main/{source}.c').touch()
    testdir.makepyprojecttoml("""
        [tool.pytest.ini_options]
        junit_path_relative_to_root = true
        junit_family = "xunit1"
    """)
    testdir.makepyfile(f"""
        import pytest

        @pytest.mark.parametrize('count', [2], indirect=True)
        @pytest.mark.parametrize('app_path', [{'|'.join(str(app) for app in apps)!r}], indirect=True)
        def test_unity(dut):
            for device, source in zip(dut, ('first', 'second')):
                device.write(
                    f'../main/{{source}}.c:1:{{source}}:PASS\\n'
                    '-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n'
                )
                device.expect_unity_test_output()
    """)

    result = testdir.runpytest('--junitxml=result.xml')
    result.assert_outcomes(passed=1)
    assert {case.get('name'): case.get('file') for case in ET.parse(root / 'result.xml').iter('testcase')} == {
        'first': 'components/first/main/first.c',
        'second': 'components/second/main/second.c',
    }


@pytest.mark.parametrize('relative', [False, True])
@pytest.mark.parametrize('paths_kind', ['mixed', 'both_inside', 'repeat'])
def test_junit_multi_dut_parent_app_paths(testdir, relative, paths_kind):
    root = Path(str(testdir.tmpdir))
    inside = str(root / 'components/first')
    outside = str(root.parent / (root.name + '-other') / 'app')
    second, second_relative = {
        'mixed': (outside, outside),
        'both_inside': (str(root / 'components/second'), 'components/second'),
        'repeat': (inside, 'components/first'),
    }[paths_kind]
    app_paths = (inside, second)
    app_path_arg = inside if paths_kind == 'repeat' else '|'.join(app_paths)
    testdir.makepyprojecttoml(f"""
        [tool.pytest.ini_options]
        junit_path_relative_to_root = {str(relative).lower()}
        junit_family = "xunit1"
    """)
    testdir.makepyfile(f"""
        import pytest

        @pytest.mark.parametrize('count', [2], indirect=True)
        @pytest.mark.parametrize('app_path', [{app_path_arg!r}], indirect=True)
        def test_paths(app_path):
            assert app_path == {app_paths!r}
    """)
    result = testdir.runpytest('--junitxml=result.xml')
    result.assert_outcomes(passed=1)
    assert next(ET.parse(root / 'result.xml').iter('testcase')).get('app_path') == '|'.join(
        ('components/first', second_relative) if relative else app_paths
    )


@pytest.mark.parametrize(
    'parallel_count, parallel_index, res',
    [
        (5, 1, 1),
        (5, 6, 0),
        (4, 1, 2),
        (4, 3, 1),
        (4, 4, 0),
        (3, 1, 2),
        (3, 3, 1),
        (2, 1, 3),
        (2, 2, 2),
    ],
)
def test_parallel_run(testdir, parallel_count, parallel_index, res):
    testdir.makepyfile(r"""
        def test_1(dut): pass
        def test_2(dut): pass
        def test_3(dut): pass
        def test_4(dut): pass
        def test_5(dut): pass
    """)

    result = testdir.runpytest(
        '--parallel-count',
        parallel_count,
        '--parallel-index',
        parallel_index,
    )

    result.assert_outcomes(passed=res)


def test_expect(testdir):
    testdir.makepyfile(r"""
        import re
        import pexpect
        import inspect
        import pytest
        import os

        def test_expect(dut):
            dut.write('this would be redirected')

            dut.expect(b'this')
            dut.expect('would')
            dut.expect('[be]{2}')
            dut.expect(re.compile(b'redirected'))

        def test_expect_return_value(redirect, dut):
            # here we use fixture `redirect` to write the sys.stdout to dut
            with redirect():
                print('this would be redirected')

            res = dut.expect('this (would) be ([cdeirt]+)')
            assert res.group() == b'this would be redirected'
            assert res.group(1) == b'would'
            assert res.group(2).decode('utf-8') == 'redirected'

        def test_expect_from_eof_at_first(dut):
            dut.write('this would be redirected')

            # close the pexpect process to generate an EOF
            dut.pexpect_proc.terminate()

            res = dut.expect(pexpect.EOF, timeout=None)
            assert res == b''

        def test_expect_from_eof_current_buffer(dut):
            dut.write('this would be redirected')
            dut.expect('this')

            # close the pexpect process to generate an EOF
            dut.pexpect_proc.terminate()

            res = dut.expect(pexpect.EOF, timeout=None)
            assert res == b' would be redirected'

        def test_expect_from_list(dut):
            dut.write('this would be redirected')

            pattern_list = ['this', b'would', '[be]+', re.compile(b'redirected')]

            for _ in range(4):
                dut.expect(pattern_list)

        def test_expect_exact(dut):
            dut.write('this would be redirected')

            dut.expect_exact('this would')
            dut.expect_exact(b'be redirected')

        def test_expect_exact_from_list(dut):
            dut.write('this would be redirected')

            pattern_list = ['this would', b'be redirected']

            for _ in range(2):
                dut.expect_exact(pattern_list)

        def test_expect_exact_all(dut):
            dut.write('this would be redirected')

            pattern_list = [b'be redirected', 'this would']  # reverse it

            res = dut.expect_exact(pattern_list, expect_all=True)
            assert res == [b'this would', b'be redirected']

        def test_expect_all(dut):
            dut.write('this would be redirected')

            pattern_list = [pexpect.TIMEOUT, 'redirect', '[be]{2}', 'would', 'this']  # reverse it

            res = dut.expect(pattern_list, expect_all=True, timeout=1)
            assert (res[0].group(), res[1].group(), res[2].group(), res[3].group(), res[4]) == (
                b'this',
                b'would',
                b'be',
                b'redirect',
                b'ed',
            )

        def test_expect_all_failed(dut):
            dut.write('this would be redirected')

            pattern_list = ['foobar', 'redirect', '[be]{2}', 'would', 'this']  # reverse it

            with pytest.raises(pexpect.TIMEOUT) as e:
                dut.expect(pattern_list, expect_all=True, timeout=1)

            assert e.value.value.startswith('Not found "[\'foobar\']"')

        def test_expect_no_matching_list(dut):  # fail
            dut.write('Hello world!')
            dut.write('Restarting')
            dut.expect('world!', not_matching=[re.compile("Hell"), "Hello"])

        def test_expect_no_matching_word(dut):  # fail
            dut.write('Hello world!')
            dut.write('Restarting')
            dut.expect('Restarting', not_matching="Hello world!")

        def test_expect_no_matching_word_pass(dut):
            dut.write('Hello world!')
            dut.write('Restarting')
            dut.expect('Restarting', not_matching="Hello world!333")

        def test_expect_no_matching_word_pass_rest(dut):
            dut.write('Hello world!')
            dut.write('Restarting')
            dut.expect('Hello world', not_matching="Restarting")

        def test_expect_exact_no_matching_list(dut):  # fail
            dut.write('Hello world!')
            dut.write('Restarting')
            dut.expect_exact('world!', not_matching=["Hell1", "Hello"])

        def test_expect_exact_no_matching_word(dut):  # fail
            dut.write('Hello world!')
            dut.write('Restarting')
            dut.expect_exact('Restarting', not_matching="Hello world!")

        def test_expect_exact_no_matching_word_pass(dut):
            dut.write('Hello world!')
            dut.write('Restarting')
            dut.expect_exact('Restarting', not_matching="Hello world!333")

        def test_expect_exact_no_matching_word_pass_rest(dut):
            dut.write('Hello world!')
            dut.write('Restarting')
            dut.expect_exact('Hello world', not_matching="Restarting")
    """)

    result = testdir.runpytest()

    result.assert_outcomes(failed=4, passed=14)


def test_expect_from_timeout(testdir):
    testdir.makepyfile(r"""
        import threading
        import pexpect

        def test_expect_from_timeout(msg_queue, dut):
            stop = threading.Event()

            def write_bytes():
                for _ in range(5):
                    if stop.is_set():
                        return
                    msg_queue.write('1')
                    stop.wait(1.5)

            write_thread = threading.Thread(target=write_bytes, daemon=True)
            write_thread.start()

            try:
                res = dut.expect(pexpect.TIMEOUT, timeout=4)
                assert res == b'111'
            finally:
                stop.set()
                write_thread.join(timeout=2)
    """)

    result = testdir.runpytest('-s')

    result.assert_outcomes(passed=1)


def test_expect_unity_test_ouput(testdir, capsys):
    testdir.makepyfile(r"""
        import pytest
        import inspect

        def test_expect_unity_test_output_basic(dut):
            dut.write(
                inspect.cleandoc(
                    '''
                foo.c:100:test_case:FAIL:Expected 2 was 1
                foo.c:101:test_case_2:FAIL:Expected 1 was 2
                foo bar.c:102:test case 3:PASS
                foo bar.c:103:test case 4:FAIL:Expected 3 was 4
                foo bar.c:103:test case: 5:FAIL:Expected 3 was 4
                -------------------
                5 Tests 4 Failures 0 Ignored
                FAIL
            '''
                )
            )
            dut.expect_unity_test_output()

            assert len(dut.testsuite.testcases) == 5
            assert dut.testsuite.attrs['failures'] == 4
            assert dut.testsuite.testcases[0].attrs['message'] == 'Expected 2 was 1'
            assert dut.testsuite.testcases[1].attrs['message'] == 'Expected 1 was 2'
            assert dut.testsuite.testcases[3].attrs['message'] == 'Expected 3 was 4'
            assert dut.testsuite.testcases[4].name == 'test case: 5'
            assert dut.testsuite.testcases[4].attrs['message'] == 'Expected 3 was 4'


        def test_expect_unity_test_output_fixture(dut):
            dut.write(
                inspect.cleandoc(
                    '''
                TEST(group, test_case)foo.c:100::FAIL:Expected 2 was 1
                TEST(group, test_case_2)foo.c:101::FAIL:Expected 1 was 2
                TEST(group, test case 3)foo bar.c:102::PASS
                TEST(group, test case 4)foo bar.c:103::FAIL:Expected 3 was 4
                TEST(group, test case: 5)foo bar.c:103::FAIL:Expected 3 was 4
                -------------------
                5 Tests 4 Failures 0 Ignored
                FAIL
            '''
                )
            )
            dut.expect_unity_test_output()

            assert len(dut.testsuite.testcases) == 5
            assert dut.testsuite.attrs['failures'] == 4
            assert dut.testsuite.testcases[0].attrs['message'] == 'Expected 2 was 1'
            assert dut.testsuite.testcases[1].attrs['message'] == 'Expected 1 was 2'
            assert dut.testsuite.testcases[3].attrs['message'] == 'Expected 3 was 4'
            assert dut.testsuite.testcases[4].name == 'test case: 5'
            assert dut.testsuite.testcases[4].attrs['message'] == 'Expected 3 was 4'
    """)

    result = testdir.runpytest()

    result.assert_outcomes(failed=2)

    assert capsys.readouterr().out.count("raise AssertionError('Unity test failed')") == 2


def test_expect_unity_test_output_multi_dut(testdir):
    testdir.makepyfile(r"""
        import pytest
        import inspect

        output = inspect.cleandoc(
                '''
            TEST(group, test_case)foo.c:100::FAIL:Expected 2 was 1
            TEST(group, test_case_2)foo.c:101::FAIL:Expected 1 was 2
            TEST(group, test case 3)foo bar.c:102::PASS
            TEST(group, test case 4)foo bar.c:103::FAIL:Expected 3 was 4
            -------------------
            4 Tests 3 Failures 0 Ignored
            FAIL
        ''')

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_expect_unity_test_output_multi_dut(dut):
            dut_0 = dut[0]
            dut_1 = dut[1]

            dut_0.write(output)
            dut_1.write(output.replace('Expected 2 was 1', 'Expected 2 was 3').replace(
                'foo bar.c:102::PASS', 'foo bar.c:102::FAIL:Second DUT failed'
            ))
            dut_0.expect_unity_test_output()
            dut_1.expect_unity_test_output()

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_expect_unity_test_output_multi_dut_record_1(dut):
            dut_1 = dut[1]
            dut_1.write(output)
            dut_1.expect_unity_test_output()
    """)

    result = testdir.runpytest('--junitxml', 'report.xml')

    try:
        result.assert_outcomes(failed=2)
    except ValueError:
        pass

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '7'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '8'

    assert [case.get('name') for case in junit_report] == [
        'test_case',
        'test_case_2',
        'test case 3',
        'test case 4',
        'test_case',
        'test_case_2',
        'test case 3',
        'test case 4',
    ]
    failure = junit_report[0].find('failure')
    assert failure is not None
    assert failure.get('message') == 'Expected 2 was 1. Expected 2 was 3'
    assert junit_report[1].find('failure') is not None
    second_failure = junit_report[2].find('failure')
    assert second_failure is not None
    assert second_failure.get('message') == 'Second DUT failed'
    assert junit_report[3].find('failure') is not None


def test_custom_unity_names_in_stash_and_final_junit(testdir):
    testdir.makeconftest("""
        import pytest
        from pytest_embedded.unity import UnityCasesStashKey

        def pytest_custom_unity_case_name(item, case_name):
            if case_name == 'skipped_case':
                return None
            return f'{item.name}::{case_name}'

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_makereport(item, call):
            yield
            if call.when != 'call':
                return
            cases = item.stash[UnityCasesStashKey]
            if item.name.startswith('test_multi'):
                assert [(case.name, case.result) for case in cases] == [
                    (f'{item.name}::shared', 'passed'),
                    (f'{item.name}::shared', 'failed'),
                ]
            elif item.name == 'test_fixture':
                assert [(case.name, case.result) for case in cases] == [
                    ('test_fixture::passed_case', 'passed'),
                    ('test_fixture::failed_case', 'failed'),
                    ('skipped_case', 'skipped'),
                ]
            else:
                assert item.name == 'test_factory'
                assert [(case.name, case.result) for case in cases] == [
                    ('test_factory::factory_case', 'passed'),
                ]
    """)
    testdir.makepyfile("""
        import pytest
        from pytest_embedded import DutFactory

        def test_fixture(dut):
            dut.testsuite.add_unity_test_cases(
                'foo.c:1:passed_case:PASS\\nfoo.c:2:failed_case:FAIL\\nfoo.c:3:skipped_case:IGNORE'
            )
            dut.testsuite.to_xml()  # a pre-rendered XML tree must still use the final names

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi(dut):
            dut[0].testsuite.add_unity_test_cases('foo.c:1:shared:PASS')
            dut[1].testsuite.add_unity_test_cases('foo.c:1:shared:FAIL')

        def test_factory():
            dut = DutFactory.create()
            dut.testsuite.add_unity_test_cases('foo.c:1:factory_case:PASS')
    """)

    result = testdir.runpytest('--junitxml=report.xml')
    result.assert_outcomes(failed=2, passed=1)
    cases = ET.parse('report.xml').getroot().findall('.//testcase')
    assert sorted((case.get('name'), case.find('failure') is not None) for case in cases) == sorted(
        [
            ('test_fixture::passed_case', False),
            ('test_fixture::failed_case', True),
            ('skipped_case', False),
            ('test_multi[2]::shared', True),
            ('test_factory::factory_case', False),
        ]
    )


def test_unity_cases_keep_original_names_without_hook(testdir):
    testdir.makeconftest("""
        import pytest
        from pytest_embedded.unity import UnityCasesStashKey

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_makereport(item, call):
            yield
            if call.when == 'call':
                assert [(case.name, case.result) for case in item.stash[UnityCasesStashKey]] == [
                    ('original', 'passed'),
                ]
    """)
    testdir.makepyfile("""
        def test_default(dut):
            dut.testsuite.add_unity_test_cases('foo.c:1:original:PASS')
    """)

    result = testdir.runpytest('--junitxml=report.xml')
    result.assert_outcomes(passed=1)
    assert [case.get('name') for case in ET.parse('report.xml').getroot().findall('.//testcase')] == ['original']


def test_expect_unity_test_output_multi_dut_with_illegal_chars(testdir):
    testdir.makepyfile(r"""
        import pytest
        import inspect

        output1 = inspect.cleandoc(
                u'''
            TEST(group, test_case_1)foo.c:100::FAIL:Expected 2 \x00 was 1
            -------------------
            4 Tests 3 Failures 0 Ignored
            FAIL
        ''')
        output2 = inspect.cleandoc(
                u'''
            TEST(group, test_case_2)foo.c:100::FAIL:Expected 2 \x00 was 1
            -------------------
            5 Tests 2 Failures 0 Ignored
            FAIL
        ''')

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_expect_unity_test_output_multi_dut_with_illegal_chars(dut):
            dut_0 = dut[0]
            dut_1 = dut[1]

            dut_0.write(output1)
            dut_1.write(output2)
            dut_0.expect_unity_test_output()
            dut_1.expect_unity_test_output()
    """)

    result = testdir.runpytest('--app-path', f'{testdir.tmpdir}/foo|{testdir.tmpdir}/bar', '--junitxml', 'report.xml')

    try:
        result.assert_outcomes(failed=1)
    except ValueError:
        pass

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '2'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '2'

    assert junit_report[0].get('name') == 'test_case_1'
    assert junit_report[0].find('failure') is not None
    assert junit_report[0].get('app_path') == f'{testdir.tmpdir}/foo'
    assert junit_report[1].get('name') == 'test_case_2'
    assert junit_report[1].find('failure') is not None
    assert junit_report[1].get('app_path') == f'{testdir.tmpdir}/bar'


def test_expect_unity_test_output_ignored_emits_skipped(testdir):
    testdir.makepyfile(r"""
        import inspect

        def test_ignored_basic(dut):
            dut.write(
                inspect.cleandoc(
                    '''
                foo.c:10:plain_ignore:IGNORE
                foo.c:11:msg_ignore:IGNORE:Not supported
                foo.c:12:pass_case:PASS
                -------------------
                3 Tests 0 Failures 2 Ignored
                OK
            '''
                )
            )
            dut.expect_unity_test_output()

        def test_ignored_fixture(dut):
            dut.write(
                inspect.cleandoc(
                    '''
                TEST(group, stdout_ignore)some log output
                foo.c:20::IGNORE
                TEST(group, msg_and_stdout_ignore)more log output
                foo.c:21::IGNORE:Requires hardware
                -------------------
                2 Tests 0 Failures 2 Ignored
                OK
            '''
                )
            )
            dut.expect_unity_test_output()
    """)

    result = testdir.runpytest('--junitxml', 'report.xml')
    result.assert_outcomes(passed=2)

    junit_report = ET.parse('report.xml').getroot()[0]
    assert junit_report.attrib['tests'] == '5'
    assert junit_report.attrib['failures'] == '0'
    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['skipped'] == '4'

    by_name = {case.get('name'): case for case in junit_report.findall('testcase')}

    plain = by_name['plain_ignore'].find('skipped')
    assert plain is not None
    assert plain.attrib == {}
    assert plain.text is None
    assert by_name['plain_ignore'].find('system-out') is None

    msg_only = by_name['msg_ignore'].find('skipped')
    assert msg_only is not None
    assert msg_only.get('message') == 'Not supported'
    assert msg_only.text is None

    stdout_only = by_name['stdout_ignore'].find('skipped')
    assert stdout_only is not None
    assert stdout_only.attrib == {}
    assert stdout_only.text == 'some log output'

    both = by_name['msg_and_stdout_ignore'].find('skipped')
    assert both is not None
    assert both.get('message') == 'Requires hardware'
    assert both.text == 'more log output'

    assert by_name['pass_case'].find('skipped') is None


def test_expect_unity_test_output_multi_dut_ignored(testdir):
    testdir.makepyfile(r"""
        import inspect
        import pytest

        output0 = inspect.cleandoc(
            '''
            TEST(group, both_ignored)log0
            foo.c:10::IGNORE:Reason 0
            TEST(group, pass_then_ignore)foo.c:11::PASS
            TEST(group, ignore_then_pass)foo.c:12::IGNORE:Only dut0 skipped
            TEST(group, ignore_then_fail)foo.c:13::IGNORE:Skipped on dut0
            TEST(group, fail_then_ignore)foo.c:14::FAIL:Failed on dut0
            TEST(group, only_dut0_ignored)foo.c:15::IGNORE
            -------------------
            6 Tests 1 Failures 4 Ignored
            FAIL
        '''
        )
        output1 = inspect.cleandoc(
            '''
            TEST(group, both_ignored)log1
            foo.c:10::IGNORE:Reason 1
            TEST(group, pass_then_ignore)foo.c:11::IGNORE:Skipped on dut1
            TEST(group, ignore_then_pass)foo.c:12::PASS
            TEST(group, ignore_then_fail)foo.c:13::FAIL:Failed on dut1
            TEST(group, fail_then_ignore)foo.c:14::IGNORE:Skipped on dut1
            -------------------
            5 Tests 1 Failures 3 Ignored
            FAIL
        '''
        )

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_ignored(dut):
            dut[0].write(output0)
            dut[1].write(output1)
            dut[0].expect_unity_test_output()
            dut[1].expect_unity_test_output()
    """)

    result = testdir.runpytest('--junitxml', 'report.xml')
    result.assert_outcomes(failed=1)

    junit_report = ET.parse('report.xml').getroot()[0]
    assert junit_report.attrib['tests'] == '6'
    assert junit_report.attrib['failures'] == '2'
    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['skipped'] == '4'

    by_name = {case.get('name'): case for case in junit_report.findall('testcase')}

    both_ignored = by_name['both_ignored'].find('skipped')
    assert both_ignored is not None
    assert both_ignored.get('message') == 'Reason 0. Reason 1'
    assert both_ignored.text == 'log0\nlog1'

    pass_then_ignore = by_name['pass_then_ignore'].find('skipped')
    assert pass_then_ignore is not None
    assert pass_then_ignore.get('message') == 'Skipped on dut1'

    ignore_then_pass = by_name['ignore_then_pass'].find('skipped')
    assert ignore_then_pass is not None
    assert ignore_then_pass.get('message') == 'Only dut0 skipped'

    assert by_name['ignore_then_fail'].find('failure') is not None
    assert by_name['ignore_then_fail'].find('skipped') is None

    assert by_name['fail_then_ignore'].find('failure') is not None
    assert by_name['fail_then_ignore'].find('skipped') is None

    assert by_name['only_dut0_ignored'].find('skipped') is not None


def test_expect_before_match(testdir):
    testdir.makepyfile(r"""
        import pexpect

        def test_expect_before_match(dut):
            dut.write('this would be redirected')

            res = dut.expect('would', return_what_before_match=True)
            assert res == b'this '

            res = dut.expect_exact('be ', return_what_before_match=True)
            assert res == b' '

            res = dut.expect('ected', return_what_before_match=True)
            assert res == b'redir'
    """)

    result = testdir.runpytest()

    result.assert_outcomes(passed=1)


def test_duplicate_stdout_popen(testdir):
    testdir.makepyfile(r"""
        import pytest
        import pexpect
        import sys
        from pytest_embedded.log import DuplicateStdoutPopen

        def test_duplicate_stdout_popen(dut, msg_queue):
            p = DuplicateStdoutPopen(msg_queue, [sys.executable, '-c', 'while True: a = input(); print(a)'])
            p.write('foo')
            dut.expect('foo')

            p.write('bar')
            dut.expect('bar')

            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('foo', timeout=1)
     """)

    result = testdir.runpytest('-s')

    result.assert_outcomes(passed=1)


def test_set_log_extension(testdir):
    testdir.makepyfile(r"""
        import pytest

        @pytest.mark.parametrize('count', [2], indirect=True)
        @pytest.mark.parametrize('logfile_extension', [
            '.log|.txt',
        ], indirect=True)
        def test_set_log_extension(dut):
            dut[0].write('foo')
            dut[0].expect_exact('foo')

            dut[1].write('bar')
            dut[1].expect_exact('bar')
    """)
    result = testdir.runpytest('--root-logdir', testdir.tmpdir)
    result.assert_outcomes(passed=1)

    for logfile in Path(testdir.tmpdir).glob('**/dut*.log'):
        assert logfile.parts[-1] == 'dut-0.log'

    for txtfile in Path(testdir.tmpdir).glob('**/dut*.txt'):
        assert txtfile.parts[-1] == 'dut-1.txt'


def test_duplicate_case_name(testdir, capsys):
    testdir.makepyfile(
        test_duplicate_name_one=r"""
        def test_duplicate_case():
            pass
    """
    )
    testdir.makepyfile(
        test_duplicate_name_two="""
            def test_duplicate_case():
                pass
        """
    )
    testdir.runpytest('--check-duplicates', 'y')

    assert "ValueError: Duplicated test function names: ['test_duplicate_case']" in capsys.readouterr().out


def test_duplicate_module_name(testdir, capsys):
    test_sub_dir = str(testdir.mkpydir('test_dir'))
    dup_module_path = testdir.makepyfile(
        test_duplicate_module=r"""
            def test_duplicate_one():
                pass
        """
    )
    os.rename(f'{dup_module_path}', os.path.join(test_sub_dir, dup_module_path.basename))
    testdir.makepyfile(
        test_duplicate_module=r"""
                    def test_duplicate_two():
                        pass
                """
    )
    testdir.runpytest('--check-duplicates', 'y')

    assert "ValueError: Duplicated test scripts: ['test_duplicate_module.py']" in capsys.readouterr().out


@pytest.mark.temp_disable_packages('pytest_embedded_serial', 'pytest_embedded_idf')
def test_temp_disable_packages():
    with pytest.raises(ImportError):
        import pytest_embedded_serial.serial

    with pytest.raises(ImportError):
        import pytest_embedded_serial  # noqa

    with pytest.raises(ImportError):
        import pytest_embedded_idf  # noqa


@pytest.mark.temp_disable_packages(
    'pytest_embedded_serial',
    'pytest_embedded_serial_esp',
    'pytest_embedded_idf',
    'pytest_embedded_qemu',
    'pytest_embedded_jtag',
    'pytest_embedded_arduino',
)
def test_quick_example(testdir):
    testdir.makepyfile(r"""
    from pytest_embedded import Dut
    import pytest

    def test_quick_example(redirect, dut: Dut):
        with pytest.raises(ImportError):
            import pytest_embedded_serial

        with redirect():
            print('this would be redirected')

        dut.expect('this')
        dut.expect_exact('would')
        dut.expect('[be]{2}')
        dut.expect_exact('redirected')
    """)
    result = testdir.runpytest('--root-logdir', testdir.tmpdir)
    result.assert_outcomes(passed=1)


@pytest.mark.skip
def test_unclosed_file_handler(testdir):
    """
    select only support fd < FD_SETSIZE (1024)

    Related Links:
        - https://github.com/python/cpython/blob/v3.11.1/Include/fileobject.h#L37
        - https://man7.org/linux/man-pages/man2/select.2.html
    """
    testdir.makepyfile(r"""
    import pytest

    @pytest.mark.parametrize("test_input", range(0, 1024))
    def test_unclosed_file_handler(test_input, dut):
        dut[0].write("foo")
        assert test_input == test_input
    """)
    result = testdir.runpytest(
        '--embedded-services',
        'serial',
        '--count',
        '3',
        '--port',
        '/dev/ttyUSB0|/dev/ttyUSB1|/dev/ttyUSB2',
        '-x',  # fail at the first fail
    )
    result.assert_outcomes(passed=1024)


def test_check_app_path_for_python_case(testdir):
    testdir.makepyfile(r"""
    import pytest


    def test_foo(dut):
        dut.write('foo')
        dut.expect_exact('foo')
    """)

    result = testdir.runpytest(
        '--junitxml',
        'report.xml',
        '--app-path',
        '/tmp/foo',
    )
    result.assert_outcomes(passed=1)

    junit_report = ET.parse('report.xml').getroot()[0]
    assert junit_report[0].get('app_path') == '/tmp/foo'

    result = testdir.runpytest(
        '--junitxml',
        'report.xml',
    )
    result.assert_outcomes(passed=1)

    junit_report = ET.parse('report.xml').getroot()[0]
    assert junit_report[0].get('app_path') == str(testdir)


class TestTargetMarkers:
    def test_add_target_as_marker_with_amount(self, pytester):
        pytester.makepyfile("""
            import pytest
            @pytest.mark.parametrize('target,count', [
                ('esp32|esp8266', 2),
                ('esp32', 2),
                ('esp32|esp8266|esp32s2', 3),
            ], indirect=True)
            def test_example(target):
                pass
        """)

        result = pytester.runpytest('--add-target-as-marker-with-amount', 'y', '-vvvv')

        result.assert_outcomes(passed=3)
        result.stdout.fnmatch_lines(
            [
                '*Unknown pytest.mark.esp32+esp8266 - is this a typo?*',
                '*Unknown pytest.mark.esp32_2 - is this a typo?*',
                '*Unknown pytest.mark.esp32+esp32s2+esp8266 - is this a typo?*',
            ]
        )

    def test_no_target_no_marker(self, pytester):
        pytester.makepyfile("""
            def test_example():
                pass
        """)

        result = pytester.runpytest(
            '--add-target-as-marker-with-amount', 'y', '--embedded-services', 'esp', '--target', 'esp32'
        )

        result.assert_outcomes(passed=1)
        assert 'Unknown pytest.mark.esp32 - is this a typo?' not in result.stdout.str()


def test_log_metric_with_path(pytester):
    metric_file = pytester.path / 'metrics.txt'
    pytester.makepyfile("""
        def test_metric(log_metric):
            log_metric('my_metric', 123.45, label1='value1', target='esp32')
    """)

    result = pytester.runpytest(f'--metric-path={metric_file}')
    result.assert_outcomes(passed=1)

    with open(metric_file) as f:
        content = f.read()

    assert content == 'my_metric{label1="value1",target="esp32"} 123.45\n'


def test_log_metric_without_path(pytester):
    pytester.makepyfile("""
        import pytest

        def test_metric_no_path(log_metric):
            with pytest.warns(UserWarning, match='`--metric-path` is not specified, `log_metric` does nothing.'):
                log_metric('my_metric', 123.45)
    """)

    result = pytester.runpytest()
    result.assert_outcomes(passed=1)


# ---------------------------------------------------------------------------
# Tests for the stdout-lock feature (_stdout_lock / set_stdout_lock / _listen)
# ---------------------------------------------------------------------------


def test_set_stdout_lock():
    """set_stdout_lock updates the module-level _STDOUT_LOCK variable."""
    import pytest_embedded.dut_factory as m
    from pytest_embedded.dut_factory import set_stdout_lock

    original = m._STDOUT_LOCK
    try:
        sentinel = object()
        set_stdout_lock(sentinel)
        assert m._STDOUT_LOCK is sentinel

        set_stdout_lock(None)
        assert m._STDOUT_LOCK is None
    finally:
        set_stdout_lock(original)


def test_listen_no_data_loss_without_lock(tmp_path):
    """_listen writes every queued message to the logfile when no lock is used."""
    import time

    from pytest_embedded.dut_factory import _ctx, _listen
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    q = MessageQueue()
    messages = [f'line_{i}\n'.encode() for i in range(20)]

    p = _ctx.Process(target=_listen, args=(q, logfile), kwargs={'with_timestamp': False})
    p.start()
    try:
        for msg in messages:
            q.put(msg)

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                content = open(logfile, 'rb').read()
                if all(msg in content for msg in messages):
                    break
            except OSError:
                pass
            time.sleep(0.05)
    finally:
        p.terminate()
        p.join(timeout=5)
        assert p.exitcode is not None, 'listener process did not terminate'

    content = open(logfile, 'rb').read()
    for msg in messages:
        assert msg in content, f'{msg!r} missing from logfile'


def test_listen_no_data_loss_with_lock(tmp_path):
    """_listen writes every queued message to the logfile when a Manager lock is used."""
    import multiprocessing
    import time

    from pytest_embedded.dut_factory import _ctx, _listen
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    q = MessageQueue()
    messages = [f'line_{i}\n'.encode() for i in range(20)]

    manager = multiprocessing.Manager()
    try:
        lock = manager.Lock()
        p = _ctx.Process(
            target=_listen,
            args=(q, logfile),
            kwargs={'with_timestamp': False, '_stdout_lock': lock},
        )
        p.start()
        try:
            for msg in messages:
                q.put(msg)

            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    content = open(logfile, 'rb').read()
                    if all(msg in content for msg in messages):
                        break
                except OSError:
                    pass
                time.sleep(0.05)
        finally:
            p.terminate()
            p.join(timeout=5)
            assert p.exitcode is not None, 'listener process did not terminate'
    finally:
        manager.shutdown()

    content = open(logfile, 'rb').read()
    for msg in messages:
        assert msg in content, f'{msg!r} missing from logfile'


def test_stdout_lock_concurrent_no_data_loss(tmp_path):
    """Two concurrent _listen processes sharing a Manager lock both preserve all data."""
    import multiprocessing
    import time

    from pytest_embedded.dut_factory import _ctx, _listen
    from pytest_embedded.log import MessageQueue

    logfile0 = str(tmp_path / 'dut0.log')
    logfile1 = str(tmp_path / 'dut1.log')
    q0 = MessageQueue()
    q1 = MessageQueue()
    messages0 = [f'dut0_line_{i}\n'.encode() for i in range(20)]
    messages1 = [f'dut1_line_{i}\n'.encode() for i in range(20)]

    manager = multiprocessing.Manager()
    try:
        lock = manager.Lock()
        p0 = _ctx.Process(
            target=_listen,
            args=(q0, logfile0),
            kwargs={'with_timestamp': False, 'count': 1, 'total': 2, '_stdout_lock': lock},
        )
        p1 = _ctx.Process(
            target=_listen,
            args=(q1, logfile1),
            kwargs={'with_timestamp': False, 'count': 2, 'total': 2, '_stdout_lock': lock},
        )
        p0.start()
        p1.start()
        try:
            # interleave writes from both DUTs to maximize lock contention
            for msg0, msg1 in zip(messages0, messages1):
                q0.put(msg0)
                q1.put(msg1)

            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    c0 = open(logfile0, 'rb').read()
                    c1 = open(logfile1, 'rb').read()
                    if all(m in c0 for m in messages0) and all(m in c1 for m in messages1):
                        break
                except OSError:
                    pass
                time.sleep(0.05)
        finally:
            p0.terminate()
            p1.terminate()
            p0.join(timeout=5)
            p1.join(timeout=5)
            assert p0.exitcode is not None, 'dut0 listener process did not terminate'
            assert p1.exitcode is not None, 'dut1 listener process did not terminate'
    finally:
        manager.shutdown()

    c0 = open(logfile0, 'rb').read()
    c1 = open(logfile1, 'rb').read()
    for msg in messages0:
        assert msg in c0, f'{msg!r} missing from dut0 logfile'
    for msg in messages1:
        assert msg in c1, f'{msg!r} missing from dut1 logfile'


def test_multi_dut_no_data_loss(testdir):
    """In a 2-DUT test, all messages written by each DUT can be expected - nothing is dropped."""
    testdir.makepyfile(r"""
        import pytest

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_concurrent_dut_writes(dut):
            n = 15
            for i in range(n):
                dut[0].write(f'dut0_msg_{i}')
                dut[1].write(f'dut1_msg_{i}')

            for i in range(n):
                dut[0].expect_exact(f'dut0_msg_{i}')
                dut[1].expect_exact(f'dut1_msg_{i}')
    """)

    result = testdir.runpytest()
    result.assert_outcomes(passed=1)


def _drain(q, deadline_s=10):
    """Collect everything the queue yields until it stays quiet for a moment."""
    import queue as _q
    import time

    chunks = []
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        try:
            chunks.append(q.get(timeout=0.2))
        except _q.Empty:
            if chunks:
                break
    return b''.join(chunks)


def test_forward_io_survives_split_multibyte_char(tmp_path):
    """A multi-byte sequence split across two appends must not kill the forwarder.

    The redirect log is written to while it is being read, so the reader keeps hitting a
    temporary EOF. Decoding there turns any UTF-8 sequence straddling that boundary into
    a UnicodeDecodeError, which the forwarder's `except Exception` swallows: the process
    exits 0 and DUT output stops for the rest of the session.
    """
    import time

    from pytest_embedded.log import MessageQueue, _PopenRedirectProcess

    logfile = str(tmp_path / 'redirect.log')
    open(logfile, 'wb').close()

    q = MessageQueue()
    p = _PopenRedirectProcess(q, logfile)
    p.start()
    try:
        with open(logfile, 'ab') as fw:
            fw.write(b'head\n')
            fw.flush()
        assert b'head\n' in _drain(q), 'nothing forwarded before the split'

        # U+2014 EM DASH, torn in half: the reader reaches EOF between the two bytes.
        with open(logfile, 'ab') as fw:
            fw.write(b'dash \xe2')
            fw.flush()
        time.sleep(0.5)
        assert p.is_alive(), f'forwarder died on a split sequence (exitcode={p.exitcode})'

        with open(logfile, 'ab') as fw:
            fw.write(b'\x80\x94 tail\n')
            fw.flush()
        assert b'dash \xe2\x80\x94 tail\n' in _drain(q), 'the split character was not reassembled'
    finally:
        p.terminate()
        p.join(timeout=5)


def test_forward_io_preserves_carriage_returns(tmp_path):
    """The forwarder passes the log through byte for byte, CR included.

    Reading in text mode used to apply universal-newline translation, so a device sending
    CRLF was forwarded as LF. The serial transport never did that, and the console writer
    and the Unity parser both handle CRLF themselves.
    """
    from pytest_embedded.log import MessageQueue, _PopenRedirectProcess

    logfile = str(tmp_path / 'redirect.log')
    open(logfile, 'wb').close()

    q = MessageQueue()
    p = _PopenRedirectProcess(q, logfile)
    p.start()
    try:
        with open(logfile, 'ab') as fw:
            fw.write(b'first\r\nsecond\r\n')
            fw.flush()
        assert _drain(q) == b'first\r\nsecond\r\n'
    finally:
        p.terminate()
        p.join(timeout=5)
