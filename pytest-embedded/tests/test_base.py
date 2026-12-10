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


# ---------------------------------------------------------------------------
# Tests for echo muting (_listen mute_event / mute_patterns / _PatternMuteFilter)
# ---------------------------------------------------------------------------


def _run_listen_with_stdout_capture(q, logfile, stdout_filepath, listen_kwargs):
    """Run _listen in a child process, redirecting module stdout to a file."""
    import pytest_embedded.dut_factory as dut_factory
    from pytest_embedded.dut_factory import _listen

    with open(stdout_filepath, 'w', encoding='utf-8') as captured:
        dut_factory._stdout = captured
        _listen(q, logfile, **listen_kwargs)


def _wait_for_file_contains(filepath: str, expected: bytes | list[bytes], timeout: float = 10.0) -> bytes:
    """Poll until a binary file contains all expected byte sequences."""
    import time

    items = [expected] if isinstance(expected, bytes) else expected
    deadline = time.monotonic() + timeout
    content = b''
    while time.monotonic() < deadline:
        try:
            with open(filepath, 'rb') as fh:
                content = fh.read()
            if all(item in content for item in items):
                return content
        except OSError:
            pass
        time.sleep(0.05)
    return content


def _wait_for_text_contains(filepath: str, expected: str | list[str], timeout: float = 10.0) -> str:
    """Poll until a UTF-8 text file contains all expected strings."""
    import time

    items = [expected] if isinstance(expected, str) else expected
    deadline = time.monotonic() + timeout
    content = ''
    while time.monotonic() < deadline:
        try:
            with open(filepath, encoding='utf-8') as fh:
                content = fh.read()
            if all(item in content for item in items):
                return content
        except OSError:
            pass
        time.sleep(0.05)
    return content


def test_normalize_mute_patterns_validation():
    """_normalize_mute_patterns accepts valid iterables and rejects malformed entries."""
    from pytest_embedded.dut_factory import _normalize_mute_patterns

    assert _normalize_mute_patterns(None) == ()
    assert _normalize_mute_patterns(()) == ()
    assert _normalize_mute_patterns([]) == ()
    assert _normalize_mute_patterns([('A', 'B')]) == (('A', 'B'),)
    assert _normalize_mute_patterns([['A', 'B'], ('C', 'D')]) == (('A', 'B'), ('C', 'D'))
    assert _normalize_mute_patterns(p for p in [('S', 'E')]) == (('S', 'E'),)

    for bad in [
        '<<<START>>>',
        b'<<<START>>>',
        ('<<<START>>>', '<<<END>>>'),
        ('AB', 'CD'),  # 2-char strings must not silently unpack to ('A', 'B')
        [('', 'END')],
        [('START', '')],
        [('ONLY_ONE',)],
        [('A', 'B', 'C')],
        [(b'START', b'END')],
        [123],
    ]:
        with pytest.raises(ValueError):
            _normalize_mute_patterns(bad)


def test_listen_backwards_compat_no_mute_args(tmp_path):
    """_listen still works when called without mute_event or mute_patterns (pre-existing API)."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    messages = [f'compat_{i}\n'.encode() for i in range(10)]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False}},
    )
    p.start()
    try:
        for msg in messages:
            q.put(msg)

        _wait_for_file_contains(logfile, messages)
        _wait_for_text_contains(stdout_file, 'compat_9\n')
    finally:
        p.terminate()
        p.join(timeout=5)
        assert p.exitcode is not None

    content = open(logfile, 'rb').read()
    stdout_content = open(stdout_file, encoding='utf-8').read()
    for i, msg in enumerate(messages):
        assert msg in content, f'{msg!r} missing from logfile'
        assert f'compat_{i}\n' in stdout_content


def test_listen_mute_event_suppresses_stdout(tmp_path):
    """When mute_event is set, _listen still writes to the logfile but skips stdout."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    event = _ctx.Event()
    event.set()

    messages = [f'muted_line_{i}\n'.encode() for i in range(10)]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_event': event}},
    )
    p.start()
    try:
        for msg in messages:
            q.put(msg)
        # Barrier: once muted_sync hits logfile, all messages above finished the mute_event check
        q.put(b'muted_sync\n')
        _wait_for_file_contains(logfile, b'muted_sync\n')

        event.clear()
        q.put(b'sentinel_after\n')
        _wait_for_text_contains(stdout_file, 'sentinel_after\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    for msg in messages:
        assert msg in content, f'{msg!r} should still be in logfile even when muted'

    stdout_content = open(stdout_file, encoding='utf-8').read()
    for i in range(10):
        assert f'muted_line_{i}' not in stdout_content
    assert 'sentinel_after\n' in stdout_content


def test_listen_mute_event_cleared_allows_stdout(tmp_path):
    """When mute_event is cleared (default), _listen writes to both logfile and stdout."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    event = _ctx.Event()  # not set = not muted

    messages = [f'unmuted_{i}\n'.encode() for i in range(5)]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_event': event}},
    )
    p.start()
    try:
        for msg in messages:
            q.put(msg)

        _wait_for_file_contains(logfile, messages)
        _wait_for_text_contains(stdout_file, 'unmuted_4\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    stdout_content = open(stdout_file, encoding='utf-8').read()
    for i, msg in enumerate(messages):
        assert msg in content
        assert f'unmuted_{i}\n' in stdout_content


def test_listen_mute_event_dynamic_toggle(tmp_path):
    """Toggling mute_event mid-stream suppresses only the muted window on stdout."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    event = _ctx.Event()

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_event': event}},
    )
    p.start()
    try:
        q.put(b'visible_1\n')
        _wait_for_text_contains(stdout_file, 'visible_1\n')

        event.set()
        q.put(b'hidden_during_mute\n')
        q.put(b'hidden_sync\n')
        _wait_for_file_contains(logfile, b'hidden_sync\n')

        event.clear()
        q.put(b'visible_2\n')
        _wait_for_text_contains(stdout_file, 'visible_2\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    assert b'visible_1\n' in content
    assert b'hidden_during_mute\n' in content
    assert b'visible_2\n' in content

    stdout_content = open(stdout_file, encoding='utf-8').read()
    assert 'visible_1\n' in stdout_content
    assert 'hidden_during_mute' not in stdout_content
    assert 'visible_2\n' in stdout_content


def test_listen_mute_patterns_auto_mutes(tmp_path):
    """mute_patterns causes _listen to auto-mute between start/end markers; logfile is unaffected."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    patterns = [('<<<START>>>', '<<<END>>>')]

    all_messages = [
        b'before\n',
        b'<<<START>>>\n',
        b'muted_payload_1\n',
        b'muted_payload_2\n',
        b'<<<END>>>\n',
        b'after\n',
    ]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_patterns': patterns}},
    )
    p.start()
    try:
        for msg in all_messages:
            q.put(msg)

        _wait_for_file_contains(logfile, b'after\n')
        _wait_for_text_contains(stdout_file, 'after\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    for msg in all_messages:
        assert msg in content, f'{msg!r} should be in logfile regardless of muting'

    stdout_content = open(stdout_file, encoding='utf-8').read()
    assert stdout_content == 'before\nafter\n'


def test_listen_mute_patterns_multiple_pairs(tmp_path):
    """Multiple mute_patterns pairs can be registered simultaneously."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    patterns = [
        ('<<<GCOV_START>>>', '<<<GCOV_END>>>'),
        ('<<<DIAG_START>>>', '<<<DIAG_END>>>'),
    ]

    all_messages = [
        b'normal_1\n',
        b'<<<GCOV_START>>>\n',
        b'gcov_data\n',
        b'<<<GCOV_END>>>\n',
        b'normal_2\n',
        b'<<<DIAG_START>>>\n',
        b'diag_data\n',
        b'<<<DIAG_END>>>\n',
        b'normal_3\n',
    ]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_patterns': patterns}},
    )
    p.start()
    try:
        for msg in all_messages:
            q.put(msg)

        _wait_for_file_contains(logfile, b'normal_3\n')
        _wait_for_text_contains(stdout_file, 'normal_3\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    for msg in all_messages:
        assert msg in content

    stdout_content = open(stdout_file, encoding='utf-8').read()
    assert stdout_content == 'normal_1\nnormal_2\nnormal_3\n'


def test_listen_empty_mute_patterns_no_effect(tmp_path):
    """Empty mute_patterns tuple has no effect — same as not passing it."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    messages = [f'pass_through_{i}\n'.encode() for i in range(10)]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_patterns': ()}},
    )
    p.start()
    try:
        for msg in messages:
            q.put(msg)

        _wait_for_file_contains(logfile, messages)
        _wait_for_text_contains(stdout_file, 'pass_through_9\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    stdout_content = open(stdout_file, encoding='utf-8').read()
    for i, msg in enumerate(messages):
        assert msg in content
        assert f'pass_through_{i}\n' in stdout_content


def test_listen_mute_patterns_wrong_end_does_not_unmute(tmp_path):
    """Matching startA then endB must NOT unmute — only endA should."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    patterns = [
        ('<<<A_START>>>', '<<<A_END>>>'),
        ('<<<B_START>>>', '<<<B_END>>>'),
    ]

    all_messages = [
        b'visible_before\n',
        b'<<<A_START>>>\n',
        b'should_be_muted\n',
        b'<<<B_END>>>\n',
        b'still_muted_after_wrong_end\n',
        b'<<<A_END>>>\n',
        b'visible_after\n',
    ]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_patterns': patterns}},
    )
    p.start()
    try:
        for msg in all_messages:
            q.put(msg)

        _wait_for_file_contains(logfile, b'visible_after\n')
        _wait_for_text_contains(stdout_file, 'visible_after\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    for msg in all_messages:
        assert msg in content, f'{msg!r} must always be written to the logfile'

    stdout_content = open(stdout_file, encoding='utf-8').read()
    assert stdout_content == 'visible_before\nvisible_after\n'


def test_listen_mute_patterns_split_across_chunks(tmp_path):
    """A mute pattern split across serial chunks triggers muting without losing surrounding output."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    patterns = [('<<<START>>>', '<<<END>>>')]

    all_messages = [
        b'before\n<<<STA',
        b'RT>>>\n',
        b'muted_payload\n',
        b'<<<EN',
        b'D>>>',
        b'\n',
        b'after\n',
    ]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': True, 'count': 1, 'total': 2, 'mute_patterns': patterns}},
    )
    p.start()
    try:
        for msg in all_messages:
            q.put(msg)

        _wait_for_file_contains(logfile, b'after\n')
        _wait_for_text_contains(stdout_file, 'after\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    for msg in all_messages:
        assert msg in content, f'{msg!r} must be in logfile'

    stdout_lines = open(stdout_file, encoding='utf-8').read().splitlines()
    assert len(stdout_lines) == 2
    assert '[dut-1] before' in stdout_lines[0]
    assert '[dut-1] after' in stdout_lines[1]
    full_stdout = '\n'.join(stdout_lines)
    assert 'muted_payload' not in full_stdout
    assert '<<<START>>>' not in full_stdout
    assert '<<<END>>>' not in full_stdout


def test_listen_mute_patterns_both_in_one_chunk(tmp_path):
    """When one chunk contains both start and end markers, payload stays off stdout while visible text remains."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    patterns = [('<<<START>>>', '<<<END>>>')]

    all_messages = [
        b'before\n<<<START>>>payload<<<END>>>\nafter\n',
        b'inline_prefix <<<START>>>hidden<<<END>>> inline_suffix\n',
        b'line_with_tail <<<START>>>hidden2<<<END>>>\nnext_line\n',
    ]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_patterns': patterns}},
    )
    p.start()
    try:
        for msg in all_messages:
            q.put(msg)

        _wait_for_file_contains(logfile, b'next_line\n')
        _wait_for_text_contains(stdout_file, 'next_line\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    content = open(logfile, 'rb').read()
    for msg in all_messages:
        assert msg in content, f'{msg!r} must be in logfile'

    stdout_content = open(stdout_file, encoding='utf-8').read()
    assert stdout_content == 'before\nafter\ninline_prefix  inline_suffix\nline_with_tail \nnext_line\n'


def test_listen_mute_patterns_earliest_match_and_edge_cases():
    """Verify earliest-match priority, false-alarm partial prefix, 1-char patterns, and unclosed mute."""
    from pytest_embedded.dut_factory import _PatternMuteFilter

    # Earliest match wins even when registered later in mute_patterns
    flt = _PatternMuteFilter((('START_A', 'END_A'), ('START_B', 'END_B')))
    chunk = 'v1\nSTART_B\nsecret_b\nSTART_A\nEND_B\nv2\nSTART_A\nsecret_a\nEND_A\nv3\n'
    assert flt.feed(chunk) == 'v1\nv2\nv3\n'

    # False-alarm partial start prefix is released intact once mismatch occurs
    flt2 = _PatternMuteFilter((('<<<START>>>', '<<<END>>>'),))
    assert flt2.feed('<<<STA') == ''
    assert flt2.feed('TUS: OK\n') == '<<<STATUS: OK\n'

    # CRLF split across chunks right after end marker is consumed cleanly
    assert flt2.feed('<<<START>>>\r\nhidden\r\n<<<END>>>') == ''
    assert flt2.feed('\r') == ''
    assert flt2.feed('\nafter_crlf\n') == 'after_crlf\n'

    # 1-character patterns work without growing internal buffer
    flt3 = _PatternMuteFilter((('<', '>'),))
    assert flt3.feed('a<hidden1>b<hidden2>c\n') == 'abc\n'
    assert flt3._buf == ''

    # Unclosed start marker remains muted for subsequent chunks
    flt4 = _PatternMuteFilter((('<<<S>>>', '<<<E>>>'),))
    assert flt4.feed('visible\n<<<S>>>\nhidden1\n') == 'visible\n'
    assert flt4.feed('hidden2\n') == ''


def test_listen_mute_event_keeps_pattern_filter_in_sync(tmp_path):
    """Pattern filter keeps tracking markers while mute_event is temporarily set."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'test.log')
    stdout_file = str(tmp_path / 'stdout.log')
    q = MessageQueue()
    event = _ctx.Event()
    patterns = [('<<<START>>>', '<<<END>>>')]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'mute_event': event, 'mute_patterns': patterns}},
    )
    p.start()
    try:
        event.set()
        q.put(b'<<<START>>>\nsecret\n<<<END>>>\n')
        q.put(b'sync_muted\n')
        _wait_for_file_contains(logfile, b'sync_muted\n')

        event.clear()
        q.put(b'visible_after_both\n')
        _wait_for_text_contains(stdout_file, 'visible_after_both\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    stdout_content = open(stdout_file, encoding='utf-8').read()
    assert 'visible_after_both\n' in stdout_content
    assert 'secret' not in stdout_content
    assert '<<<START>>>' not in stdout_content
    assert '<<<END>>>' not in stdout_content


# ---------------------------------------------------------------------------
# Tests for Dut mute_echo / unmute_echo / muted_echo
# ---------------------------------------------------------------------------


def _make_dut_with_pipe(tmp_path, mute_event=None):
    """Helper: create a Dut backed by an OS pipe for unit testing."""
    import os

    from pytest_embedded.dut import Dut
    from pytest_embedded.log import MessageQueue, PexpectProcess

    rd, wr = os.pipe()
    fr = os.fdopen(rd, 'rb', 0)
    fw = os.fdopen(wr, 'wb', 0)
    proc = PexpectProcess(fr)
    q = MessageQueue()
    dut = Dut(
        pexpect_proc=proc,
        msg_queue=q,
        app=None,
        pexpect_logfile=str(tmp_path / 'dut.log'),
        test_case_name='test',
        _mute_event=mute_event,
    )
    return dut, fw, fr


def test_dut_mute_echo_sets_event(tmp_path):
    """Dut.mute_echo() sets the event; unmute_echo() clears it."""
    from pytest_embedded.dut_factory import _ctx

    event = _ctx.Event()
    assert not event.is_set()

    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=event)
    try:
        dut.mute_echo()
        assert event.is_set()

        dut.unmute_echo()
        assert not event.is_set()
    finally:
        fw.close()
        fr.close()


def test_dut_muted_echo_context_manager(tmp_path):
    """muted_echo() sets event on entry, restores on normal exit, exception, and nesting."""
    from pytest_embedded.dut_factory import _ctx

    event = _ctx.Event()
    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=event)
    try:
        assert not event.is_set()
        with dut.muted_echo():
            assert event.is_set()
            # Nested muted_echo must not unmute the outer scope on exit
            with dut.muted_echo():
                assert event.is_set()
            assert event.is_set()
        assert not event.is_set()

        # Exception inside muted_echo must still restore unmuted state
        with pytest.raises(RuntimeError, match='boom'):
            with dut.muted_echo():
                assert event.is_set()
                raise RuntimeError('boom')
        assert not event.is_set()
    finally:
        fw.close()
        fr.close()


def test_dut_mute_echo_without_event_is_noop(tmp_path):
    """mute_echo / unmute_echo are no-ops when _mute_event is None (backwards compat)."""
    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=None)
    try:
        dut.mute_echo()
        dut.unmute_echo()
        with dut.muted_echo():
            pass
    finally:
        fw.close()
        fr.close()


# ---------------------------------------------------------------------------
# Tests for Dut.capture_payload / capture_payload_to_file
# ---------------------------------------------------------------------------


def test_capture_payload_returns_bytes_between_markers(tmp_path):
    """capture_payload returns the raw bytes between start and end markers."""
    import threading
    import time

    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=None)
    payload = b'<<<START>>>\nHELLO_PAYLOAD\n<<<END>>>\n'

    def _write():
        time.sleep(0.1)
        fw.write(payload)
        fw.flush()

    t = threading.Thread(target=_write, daemon=True)
    t.start()
    try:
        result = dut.capture_payload('<<<START>>>', '<<<END>>>', start_timeout=5, timeout=5)
        t.join(timeout=5)
    finally:
        fw.close()
        fr.close()

    assert result is not None
    assert b'HELLO_PAYLOAD' in result


def test_capture_payload_exact_regex_metacharacters(tmp_path):
    """capture_payload treats start/end markers as exact literals, not regexes."""
    import threading
    import time

    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=None)
    payload = b'noise [P] ***START***\nLITERAL_BODY\n***END*** [PAYLOAD_START]BODY2[PAYLOAD_END]'

    def _write():
        time.sleep(0.1)
        fw.write(payload)
        fw.flush()

    t = threading.Thread(target=_write, daemon=True)
    t.start()
    try:
        res1 = dut.capture_payload('***START***', '***END***', start_timeout=5, timeout=5)
        res2 = dut.capture_payload('[PAYLOAD_START]', '[PAYLOAD_END]', start_timeout=5, timeout=5)
        t.join(timeout=5)
    finally:
        fw.close()
        fr.close()

    assert res1 == b'\nLITERAL_BODY\n'
    assert res2 == b'BODY2'


def test_capture_payload_empty_payload(tmp_path):
    """capture_payload returns empty bytes (not None) when markers are adjacent."""
    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=None)
    try:
        fw.write(b'<<<S>>><<<E>>>')
        fw.flush()
        result = dut.capture_payload('<<<S>>>', '<<<E>>>', start_timeout=2, timeout=2)
    finally:
        fw.close()
        fr.close()

    assert result == b''


def test_capture_payload_returns_none_on_timeout(tmp_path):
    """capture_payload returns None when start marker is not seen."""
    dut, fw, fr = _make_dut_with_pipe(tmp_path)
    try:
        result = dut.capture_payload('<<<NEVER>>>', '<<<END>>>', start_timeout=0.5, timeout=0.5)
    finally:
        fw.close()
        fr.close()

    assert result is None


def test_capture_payload_returns_none_on_end_timeout(tmp_path):
    """capture_payload returns None when start marker is seen but end marker times out."""
    dut, fw, fr = _make_dut_with_pipe(tmp_path)
    try:
        fw.write(b'<<<START>>>\npartial_body_without_end\n')
        fw.flush()
        result = dut.capture_payload('<<<START>>>', '<<<END>>>', start_timeout=2, timeout=0.5)
    finally:
        fw.close()
        fr.close()

    assert result is None


def test_capture_payload_returns_none_on_eof(tmp_path):
    """capture_payload returns None on EOF before start or before end."""
    dut1, fw1, fr1 = _make_dut_with_pipe(tmp_path)
    try:
        fw1.close()
        assert dut1.capture_payload('<<<S>>>', '<<<E>>>', start_timeout=2, timeout=2) is None
    finally:
        fr1.close()

    dut2, fw2, fr2 = _make_dut_with_pipe(tmp_path)
    try:
        fw2.write(b'<<<S>>>\npartial')
        fw2.flush()
        fw2.close()
        assert dut2.capture_payload('<<<S>>>', '<<<E>>>', start_timeout=2, timeout=2) is None
    finally:
        fr2.close()


def test_capture_payload_mute_flag_toggles_event(tmp_path):
    """capture_payload(mute=True) sets _mute_event while capturing and restores it on exit/timeout."""
    import threading
    import time

    from pytest_embedded.dut_factory import _ctx

    event = _ctx.Event()
    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=event)
    seen_muted_during_capture = False

    def _write():
        nonlocal seen_muted_during_capture
        time.sleep(0.15)
        seen_muted_during_capture = event.is_set()
        fw.write(b'<<<S>>>DATA<<<E>>>')
        fw.flush()

    t = threading.Thread(target=_write, daemon=True)
    t.start()
    try:
        assert not event.is_set()
        res = dut.capture_payload('<<<S>>>', '<<<E>>>', start_timeout=5, timeout=5, mute=True)
        t.join(timeout=5)
        assert res == b'DATA'
        assert seen_muted_during_capture is True
        assert not event.is_set()

        # Timeout with mute=True still clears the event
        assert dut.capture_payload('<<<NEVER>>>', '<<<E>>>', start_timeout=0.3, timeout=0.3, mute=True) is None
        assert not event.is_set()

        # Pre-existing mute stays muted after capture_payload(mute=True)
        event.set()
        fw.write(b'<<<S>>>DATA2<<<E>>>')
        fw.flush()
        assert dut.capture_payload('<<<S>>>', '<<<E>>>', start_timeout=2, timeout=2, mute=True) == b'DATA2'
        assert event.is_set()
    finally:
        fw.close()
        fr.close()


def test_capture_payload_to_file_writes_data(tmp_path):
    """capture_payload_to_file creates a file cleanly without extra blank lines around markers."""
    import threading
    import time

    out_file = tmp_path / 'nested' / 'dir' / 'captured.txt'
    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=None)
    payload = b'<<<S>>>\nDATA_LINE_1\nDATA_LINE_2\n<<<E>>>\n'

    def _write():
        time.sleep(0.1)
        fw.write(payload)
        fw.flush()

    t = threading.Thread(target=_write, daemon=True)
    t.start()
    try:
        ok = dut.capture_payload_to_file(
            '<<<S>>>',
            '<<<E>>>',
            filepath=out_file,
            start_timeout=5,
            timeout=5,
            append=False,
            include_markers=True,
        )
        t.join(timeout=5)
    finally:
        fw.close()
        fr.close()

    assert ok is True
    assert out_file.read_text(encoding='utf-8') == '<<<S>>>\nDATA_LINE_1\nDATA_LINE_2\n<<<E>>>\n'


def test_capture_payload_to_file_options(tmp_path):
    """Test include_markers=False, inline markers, append=False overwrite, non-UTF-8 bytes, and write error."""
    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=None)
    try:
        # Verify writing without surrounding start/end markers
        no_markers_file = tmp_path / 'no_markers.txt'
        fw.write(b'<<<S>>>RAW_BODY<<<E>>>')
        fw.flush()
        assert (
            dut.capture_payload_to_file(
                '<<<S>>>', '<<<E>>>', filepath=no_markers_file, start_timeout=2, timeout=2, include_markers=False
            )
            is True
        )
        assert no_markers_file.read_text(encoding='utf-8') == 'RAW_BODY'

        # Inline payload (no surrounding newlines) still wraps markers on separate lines
        inline_file = tmp_path / 'inline.txt'
        inline_file.write_text('OLD_STALE_CONTENT\n', encoding='utf-8')
        fw.write(b'<<<S>>>INLINE_DATA<<<E>>>')
        fw.flush()
        assert (
            dut.capture_payload_to_file(
                '<<<S>>>',
                '<<<E>>>',
                filepath=inline_file,
                start_timeout=2,
                timeout=2,
                append=False,
                include_markers=True,
            )
            is True
        )
        assert inline_file.read_text(encoding='utf-8') == '<<<S>>>\nINLINE_DATA\n<<<E>>>\n'

        # Non-UTF-8 bytes are replaced safely and written as UTF-8
        bin_file = tmp_path / 'non_utf8.txt'
        fw.write(b'<<<S>>>\xff\xfeOK<<<E>>>')
        fw.flush()
        assert (
            dut.capture_payload_to_file(
                '<<<S>>>', '<<<E>>>', filepath=bin_file, start_timeout=2, timeout=2, include_markers=False
            )
            is True
        )
        assert bin_file.read_text(encoding='utf-8') == '\ufffd\ufffdOK'

        # Writing to an existing directory fails cleanly and returns False
        dir_target = tmp_path / 'a_directory'
        dir_target.mkdir()
        fw.write(b'<<<S>>>DATA<<<E>>>')
        fw.flush()
        assert (
            dut.capture_payload_to_file('<<<S>>>', '<<<E>>>', filepath=dir_target, start_timeout=2, timeout=2) is False
        )
    finally:
        fw.close()
        fr.close()


def test_capture_payload_to_file_append_mode(tmp_path):
    """capture_payload_to_file with append=True accumulates data across calls."""
    import threading
    import time

    out_file = str(tmp_path / 'appended.txt')
    dut, fw, fr = _make_dut_with_pipe(tmp_path, mute_event=None)

    def _write_two_payloads():
        time.sleep(0.1)
        fw.write(b'<<<S>>>\nBOOT1_DATA\n<<<E>>>\n')
        fw.flush()
        time.sleep(0.1)
        fw.write(b'<<<S>>>\nBOOT2_DATA\n<<<E>>>\n')
        fw.flush()

    t = threading.Thread(target=_write_two_payloads, daemon=True)
    t.start()
    try:
        ok1 = dut.capture_payload_to_file('<<<S>>>', '<<<E>>>', filepath=out_file, start_timeout=5, timeout=5)
        ok2 = dut.capture_payload_to_file('<<<S>>>', '<<<E>>>', filepath=out_file, start_timeout=5, timeout=5)
        t.join(timeout=5)
    finally:
        fw.close()
        fr.close()

    assert ok1 is True
    assert ok2 is True
    content = open(out_file, encoding='utf-8').read()
    assert content == '<<<S>>>\nBOOT1_DATA\n<<<E>>>\n<<<S>>>\nBOOT2_DATA\n<<<E>>>\n'


def test_capture_payload_to_file_returns_false_on_timeout(tmp_path):
    """capture_payload_to_file returns False when start marker is never seen."""
    import os

    out_file = str(tmp_path / 'nodata.txt')
    dut, fw, fr = _make_dut_with_pipe(tmp_path)
    try:
        ok = dut.capture_payload_to_file('<<<NEVER>>>', '<<<END>>>', filepath=out_file, start_timeout=0.5, timeout=0.5)
    finally:
        fw.close()
        fr.close()

    assert ok is False
    assert not os.path.exists(out_file)


# ---------------------------------------------------------------------------
# Tests for mute_patterns / _mute_event fixtures (via testdir)
# ---------------------------------------------------------------------------


def test_mute_patterns_fixture_default(testdir):
    """The default mute_patterns fixture returns an empty tuple."""
    testdir.makepyfile("""
        def test_default_patterns(mute_patterns):
            assert mute_patterns == ()
    """)

    result = testdir.runpytest()
    result.assert_outcomes(passed=1)


def test_mute_event_fixture_exists(testdir):
    """The _mute_event fixture is created and is usable."""
    testdir.makepyfile("""
        def test_event_exists(_mute_event):
            assert _mute_event is not None
            assert not _mute_event.is_set()
            _mute_event.set()
            assert _mute_event.is_set()
            _mute_event.clear()
    """)

    result = testdir.runpytest()
    result.assert_outcomes(passed=1)


def test_mute_patterns_override_in_conftest(testdir):
    """Projects can override mute_patterns in conftest.py to register custom patterns."""
    testdir.makeconftest("""
        import pytest

        @pytest.fixture
        def mute_patterns():
            return [("<<<CUSTOM_START>>>", "<<<CUSTOM_END>>>")]
    """)
    testdir.makepyfile("""
        def test_custom_patterns(mute_patterns):
            assert len(mute_patterns) == 1
            assert mute_patterns[0] == ("<<<CUSTOM_START>>>", "<<<CUSTOM_END>>>")
    """)

    result = testdir.runpytest()
    result.assert_outcomes(passed=1)


def test_invalid_mute_patterns_in_conftest_raises_error(testdir):
    """Malformed mute_patterns fails fast during fixture setup instead of silently crashing listener."""
    testdir.makeconftest("""
        import pytest

        @pytest.fixture
        def mute_patterns():
            return ("<<<START>>>", "<<<END>>>")  # missing outer sequence
    """)
    testdir.makepyfile("""
        def test_invalid(dut):
            pass
    """)

    result = testdir.runpytest()
    result.assert_outcomes(errors=1)
    assert 'Invalid mute_patterns entry' in result.stdout.str()


# ---------------------------------------------------------------------------
# Integration: mute_patterns + dut echo suppression (via testdir)
# ---------------------------------------------------------------------------


def test_mute_patterns_integration_with_dut(testdir):
    """mute_patterns auto-mutes stdout between markers while data still reaches pexpect."""
    testdir.makeconftest("""
        import pytest

        @pytest.fixture
        def mute_patterns():
            return [("<<<BLOCK_START>>>", "<<<BLOCK_END>>>")]
    """)
    testdir.makepyfile("""
        def test_muted_payload(dut, redirect):
            with redirect():
                print("before_marker")
                print("<<<BLOCK_START>>>")
                print("secret_payload_data")
                print("<<<BLOCK_END>>>")
                print("after_marker")

            dut.expect_exact("before_marker")
            dut.expect_exact("<<<BLOCK_START>>>")
            dut.expect_exact("secret_payload_data")
            dut.expect_exact("<<<BLOCK_END>>>")
            dut.expect_exact("after_marker")
            # Barrier: once _listen writes sync_done to logfile, after_marker has flushed to stdout
            dut.write(b"sync_done\\n")
            dut.expect_exact("sync_done")
    """)

    result = testdir.runpytest_subprocess('-s')
    result.assert_outcomes(passed=1)
    stdout = result.stdout.str()
    assert 'before_marker' in stdout
    assert 'after_marker' in stdout
    assert 'secret_payload_data' not in stdout
    assert '<<<BLOCK_START>>>' not in stdout
    assert '<<<BLOCK_END>>>' not in stdout


def test_dut_capture_payload_integration(testdir):
    """capture_payload works inside a real pytest-embedded session."""
    testdir.makepyfile("""
        import threading

        def test_capture(dut, redirect):
            def _emit():
                import time
                time.sleep(0.3)
                with redirect():
                    print("<<<CAP_START>>>")
                    print("captured_line_1")
                    print("captured_line_2")
                    print("<<<CAP_END>>>")

            t = threading.Thread(target=_emit, daemon=True)
            t.start()

            data = dut.capture_payload("<<<CAP_START>>>", "<<<CAP_END>>>", start_timeout=5, timeout=5)
            t.join(timeout=5)

            assert data is not None
            text = data.decode('utf-8', errors='replace')
            assert "captured_line_1" in text
            assert "captured_line_2" in text
    """)

    result = testdir.runpytest('-s')
    result.assert_outcomes(passed=1)


def test_backwards_compat_no_mute_patterns_no_event(testdir):
    """Tests that don't use mute_patterns or _mute_event work identically to before."""
    testdir.makepyfile("""
        def test_basic_expect(dut, redirect):
            with redirect():
                print("hello world")

            dut.expect_exact("hello world")
    """)

    result = testdir.runpytest('-s')
    result.assert_outcomes(passed=1)


def test_multi_dut_with_mute_patterns(testdir):
    """mute_patterns works in multi-DUT mode and per-DUT mute_echo is isolated across DUTs."""
    testdir.makeconftest("""
        import pytest

        @pytest.fixture
        def mute_patterns():
            return [("<<<MUTE_START>>>", "<<<MUTE_END>>>")]
    """)
    testdir.makepyfile(r"""
        import pytest

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_mute(dut):
            dut[0].write(b'hello_from_dut0\n<<<MUTE_START>>>\ndut0_secret_pattern\n<<<MUTE_END>>>\nafter_dut0\n')
            dut[1].write(b'hello_from_dut1\n')

            dut[0].expect_exact('after_dut0')
            dut[1].expect_exact('hello_from_dut1')

            # Manual mute on dut[0] must not suppress dut[1]
            with dut[0].muted_echo():
                dut[0].write(b'dut0_manual_secret\n')
                dut[0].write(b'dut0_manual_sync\n')
                dut[1].write(b'dut1_visible_during_dut0_mute\n')
                dut[0].expect_exact('dut0_manual_sync')
                dut[1].expect_exact('dut1_visible_during_dut0_mute')

            dut[0].write(b'sync_dut0\n')
            dut[1].write(b'sync_dut1\n')
            dut[0].expect_exact('sync_dut0')
            dut[1].expect_exact('sync_dut1')
    """)

    result = testdir.runpytest_subprocess('-s')
    result.assert_outcomes(passed=1)
    stdout = result.stdout.str()
    assert 'hello_from_dut0' in stdout
    assert 'after_dut0' in stdout
    assert 'hello_from_dut1' in stdout
    assert 'dut1_visible_during_dut0_mute' in stdout
    assert 'dut0_secret_pattern' not in stdout
    assert 'dut0_manual_secret' not in stdout


def test_multi_dut_default_mute_patterns(testdir):
    """Default empty mute_patterns does not break multi-DUT mode."""
    testdir.makepyfile(r"""
        import pytest

        @pytest.mark.parametrize('count', [2], indirect=True)
        def test_multi_dut_default(dut):
            dut[0].write(b'msg_a')
            dut[1].write(b'msg_b')

            dut[0].expect_exact('msg_a')
            dut[1].expect_exact('msg_b')
    """)

    result = testdir.runpytest('-s')
    result.assert_outcomes(passed=1)


def test_dut_factory_create_inherits_and_overrides_mute_patterns(testdir):
    """DutFactory.create() inherits mute_patterns by default, supports explicit overrides, and supports mute_echo."""
    testdir.makeconftest("""
        import pytest

        @pytest.fixture
        def mute_patterns():
            return [("<<<FAC_START>>>", "<<<FAC_END>>>")]
    """)
    testdir.makepyfile(r"""
        from pytest_embedded.dut_factory import DutFactory

        def test_factory_mute(dut):
            inherited = DutFactory.create()
            inherited.write(b'fac_before\n<<<FAC_START>>>\nfac_hidden\n<<<FAC_END>>>\nfac_after\n')
            data = inherited.capture_payload('<<<FAC_START>>>', '<<<FAC_END>>>', start_timeout=5, timeout=5)
            assert data is not None and b'fac_hidden' in data
            inherited.expect_exact('fac_after')

            # Explicit mute_patterns=() disables inherited patterns on that factory DUT
            unmuted = DutFactory.create(mute_patterns=())
            unmuted.write(b'<<<FAC_START>>>\nfac_explicitly_visible\n<<<FAC_END>>>\n')
            unmuted.expect_exact('<<<FAC_END>>>')
            inherited.write(b'sync_inherited\n')
            unmuted.write(b'sync_unmuted\n')
            inherited.expect_exact('sync_inherited')
            unmuted.expect_exact('sync_unmuted')
    """)

    result = testdir.runpytest_subprocess('-s')
    result.assert_outcomes(passed=1)
    stdout = result.stdout.str()
    assert 'fac_before' in stdout
    assert 'fac_after' in stdout
    assert 'fac_hidden' not in stdout
    assert 'fac_explicitly_visible' in stdout


# ---------------------------------------------------------------------------
# Backwards-compatibility tests
# ---------------------------------------------------------------------------


def test_backwards_compat_non_dut_test_never_invokes_mute_patterns(testdir):
    """Plain tests that do not use dut or DutFactory must not evaluate mute_patterns."""
    testdir.makeconftest("""
        import pytest

        @pytest.fixture
        def mute_patterns():
            raise AssertionError("mute_patterns should not be invoked for non-DUT tests")
    """)
    testdir.makepyfile("""
        def test_plain_unit():
            assert 1 + 1 == 2
    """)

    result = testdir.runpytest()
    result.assert_outcomes(passed=1)


def test_backwards_compat_dut_factory_without_dut_fixture(testdir):
    """DutFactory.create() without requesting the dut fixture works with and without mute_patterns."""
    testdir.makeconftest("""
        import pytest

        @pytest.fixture
        def mute_patterns():
            return [("<<<NO_DUT_START>>>", "<<<NO_DUT_END>>>")]
    """)
    testdir.makepyfile(r"""
        from pytest_embedded.dut_factory import DutFactory

        def test_factory_only():
            d = DutFactory.create()
            d.write(b'before_factory\n<<<NO_DUT_START>>>\nhidden_factory\n<<<NO_DUT_END>>>\nafter_factory\n')
            d.expect_exact('after_factory')
            d.write(b'sync_factory\n')
            d.expect_exact('sync_factory')
    """)

    result = testdir.runpytest_subprocess('-s')
    result.assert_outcomes(passed=1)
    stdout = result.stdout.str()
    assert 'before_factory' in stdout
    assert 'after_factory' in stdout
    assert 'hidden_factory' not in stdout


def test_backwards_compat_custom_dut_and_listener_gn_old_signatures(tmp_path):
    """Old positional signatures for Dut.__init__ and _listener_gn remain fully compatible."""
    import os

    from pytest_embedded.dut import Dut
    from pytest_embedded.dut_factory import _listener_gn
    from pytest_embedded.log import MessageQueue, PexpectProcess

    # Old 5-arg positional call to _listener_gn (no _stdout_lock, _mute_event, mute_patterns)
    logfile = str(tmp_path / 'sub' / 'old_sig.log')
    q = MessageQueue()
    p = _listener_gn(q, logfile, False, 1, 1)
    p.start()
    try:
        q.put(b'hello_old_sig\n')
        content = _wait_for_file_contains(logfile, b'hello_old_sig\n')
        assert b'hello_old_sig\n' in content
    finally:
        p.terminate()
        p.join(timeout=5)

    # Custom Dut subclass using old positional super().__init__ without _mute_event
    class CustomDut(Dut):
        def __init__(self, pexpect_proc, msg_queue, app, pexpect_logfile, test_case_name):
            super().__init__(pexpect_proc, msg_queue, app, pexpect_logfile, test_case_name)

    rd, wr = os.pipe()
    fr = os.fdopen(rd, 'rb', 0)
    fw = os.fdopen(wr, 'wb', 0)
    try:
        custom_dut = CustomDut(PexpectProcess(fr), MessageQueue(), None, str(tmp_path / 'c.log'), 'custom')
        custom_dut.mute_echo()
        custom_dut.unmute_echo()
        with custom_dut.muted_echo():
            fw.write(b'<<<S>>>ok<<<E>>>')
            fw.flush()
            assert custom_dut.capture_payload('<<<S>>>', '<<<E>>>', start_timeout=2, timeout=2, mute=True) == b'ok'
    finally:
        fw.close()
        fr.close()


def test_backwards_compat_listen_exact_output_parity_without_muting(tmp_path):
    """Without muting, _listen preserves exact formatting for partial lines, CRLF, multi-line chunks, and prefixes."""
    from pytest_embedded.dut_factory import _ctx
    from pytest_embedded.log import MessageQueue

    logfile = str(tmp_path / 'parity.log')
    stdout_file = str(tmp_path / 'parity_stdout.log')
    q = MessageQueue()

    chunks = [
        b'part1_',
        b'part2\r\n',
        b'lineA\nlineB\npartial_tail',
        b'_end\n',
        b'split_cr\r',
        b'\nblank_follows\n\nlast\n',
    ]

    p = _ctx.Process(
        target=_run_listen_with_stdout_capture,
        args=(q, logfile, stdout_file),
        kwargs={'listen_kwargs': {'with_timestamp': False, 'count': 2, 'total': 2}},
    )
    p.start()
    try:
        for chunk in chunks:
            q.put(chunk)
        _wait_for_text_contains(stdout_file, '[dut-2] last\n')
    finally:
        p.terminate()
        p.join(timeout=5)

    assert open(logfile, 'rb').read() == b''.join(chunks)
    expected_stdout = (
        '[dut-2] part1_part2\n'
        '[dut-2] lineA\n'
        '[dut-2] lineB\n'
        '[dut-2] partial_tail_end\n'
        '[dut-2] split_cr\r\n'
        '[dut-2] blank_follows\n'
        '[dut-2] \n'
        '[dut-2] last\n'
    )
    assert open(stdout_file, encoding='utf-8', newline='').read() == expected_stdout


def test_backwards_compat_session_scoped_mute_patterns_and_unity_junit(testdir):
    """Session-scoped mute_patterns works alongside Unity JUnit parsing and --with-timestamp n."""
    testdir.makeconftest("""
        import pytest

        @pytest.fixture(scope='session')
        def mute_patterns():
            return [("<<<UNITY_START>>>", "<<<UNITY_END>>>")]
    """)
    testdir.makepyfile("""
        def test_unity_with_mute(dut, redirect):
            with redirect():
                print("before_unity")
                print("<<<UNITY_START>>>")
                print("test_case.c:10:test_pass:PASS")
                print("-----------------------")
                print("1 Tests 0 Failures 0 Ignored")
                print("OK")
                print("<<<UNITY_END>>>")
                print("after_unity")

            dut.expect_unity_test_output()
            assert len(dut.testsuite.testcases) == 1
            assert dut.testsuite.testcases[0].name == 'test_pass'
            assert dut.testsuite.testcases[0].result == 'PASS'
            dut.expect_exact("after_unity")
            dut.write(b"sync_unity\\n")
            dut.expect_exact("sync_unity")
    """)

    result = testdir.runpytest_subprocess('-s', '--with-timestamp', 'n', '--junitxml', 'unity.xml')
    result.assert_outcomes(passed=1)
    stdout = result.stdout.str()
    assert 'before_unity' in stdout
    assert 'after_unity' in stdout
    assert 'test_case.c:10:test_pass:PASS' not in stdout

    import xml.etree.ElementTree as ET

    root = ET.parse(str(testdir.tmpdir / 'unity.xml')).getroot()
    tc = root.find('.//testcase[@name="test_pass"]')
    assert tc is not None


def test_backwards_compat_xdist_workers(testdir):
    """Echo muting and payload capture work cleanly under pytest-xdist parallel workers."""
    pytest.importorskip('xdist')
    testdir.makeconftest("""
        import pytest

        @pytest.fixture
        def mute_patterns():
            return [("<<<XD_START>>>", "<<<XD_END>>>")]
    """)
    testdir.makepyfile("""
        import pytest

        @pytest.mark.parametrize('idx', [0, 1, 2, 3])
        def test_xdist_item(dut, idx):
            dut.write(f'visible_{idx}\\n<<<XD_START>>>\\npayload_{idx}\\n<<<XD_END>>>\\nafter_{idx}\\n'.encode())
            data = dut.capture_payload('<<<XD_START>>>', '<<<XD_END>>>', start_timeout=5, timeout=5)
            assert data is not None
            assert f'payload_{idx}'.encode() in data
            dut.expect_exact(f'after_{idx}')
    """)

    result = testdir.runpytest_subprocess('-n', '2')
    result.assert_outcomes(passed=4)
