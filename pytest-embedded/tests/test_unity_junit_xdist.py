import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

xdist_only = pytest.mark.skipif(importlib.util.find_spec('xdist') is None, reason='pytest-xdist is not installed')
STRESS_WORKERS = 8
STRESS_TESTS = 64

MIXED_UNITY_OUTPUT = """\
TEST(group, unity_pass)foo.c:100::PASS
TEST(group, unity_fail)foo.c:101::FAIL:Expected 2 was 1
TEST(group, unity_ignore)foo.c:102::IGNORE:Not supported
-------------------
3 Tests 1 Failures 1 Ignored
FAIL
"""

PASSING_UNITY_OUTPUT = """\
TEST(group, unity_pass_a)foo.c:100::PASS
TEST(group, unity_pass_b)foo.c:101::PASS
-------------------
2 Tests 0 Failures 0 Ignored
OK
"""


def _run_args(use_xdist: bool) -> list[str]:
    return ['-n', '2', '--max-worker-restart=0'] if use_xdist else ['-p', 'no:xdist']


def _make_unity_module(testdir, module_name: str, test_name: str, output: str) -> None:
    testdir.makepyfile(
        **{
            module_name: f"""\
def {test_name}(dut):
    dut.write({output!r})
    dut.expect_unity_test_output()
"""
        }
    )


def _junit_cases(path='report.xml'):
    root = ET.parse(path).getroot()
    suite = root if root.tag == 'testsuite' else root.find('testsuite')
    assert suite is not None
    return suite, list(suite.findall('testcase'))


def test_xdist_is_not_a_runtime_dependency():
    pyproject = Path(__file__).parents[1] / 'pyproject.toml'
    project_config = pyproject.read_text().split('[project]', maxsplit=1)[1].split('\n[', maxsplit=1)[0]
    runtime_dependencies = project_config.split('dependencies = [', maxsplit=1)[1].split(']', maxsplit=1)[0]

    assert 'xdist' not in runtime_dependencies.lower()


@pytest.mark.parametrize(
    'use_xdist',
    [
        False,
        pytest.param(True, marks=xdist_only),
    ],
)
@pytest.mark.parametrize('mode', ['replace', 'merge'])
def test_unity_junit_pass_fail_ignore(testdir, use_xdist, mode):
    _make_unity_module(testdir, 'test_one', 'test_one', MIXED_UNITY_OUTPUT)
    _make_unity_module(testdir, 'test_two', 'test_two', MIXED_UNITY_OUTPUT)

    result = testdir.runpytest(
        *_run_args(use_xdist),
        '--junitxml',
        'report.xml',
        '--unity-test-report-mode',
        mode,
    )

    result.assert_outcomes(failed=2)
    if use_xdist:
        assert 'gw0' in result.stdout.str()
        assert 'gw1' in result.stdout.str()

    suite, cases = _junit_cases()
    unity_cases = [case for case in cases if case.get('is_unity_case') == '1']
    python_cases = [case for case in cases if case.get('is_unity_case') == '0']

    assert len(unity_cases) == 6
    assert len(python_cases) == (0 if mode == 'replace' else 2)
    assert suite.get('tests') == '6'
    assert suite.get('failures') == '2'
    assert suite.get('skipped') == '2'
    assert suite.get('errors') == '0'
    assert [case.get('name') for case in unity_cases].count('unity_pass') == 2
    assert [case.get('name') for case in unity_cases].count('unity_fail') == 2
    assert [case.get('name') for case in unity_cases].count('unity_ignore') == 2
    if use_xdist:
        assert {case.get('pytest_embedded_test_case') for case in unity_cases} == {'test_one', 'test_two'}
        assert all(case.get('classname') for case in unity_cases)
    else:
        assert all(case.get('pytest_embedded_test_case') is None for case in unity_cases)
        assert all(case.get('classname') is None for case in unity_cases)


@pytest.mark.parametrize(
    'run_args',
    [
        ['-p', 'no:xdist'],
        pytest.param(['-n', '1'], marks=xdist_only),
        pytest.param(['-n', '2', '--dist=loadfile'], marks=xdist_only),
    ],
)
def test_unity_junit_identity_for_same_named_tests(testdir, run_args):
    for module, unity_case in [('test_first', 'unity_first'), ('test_second', 'unity_second')]:
        _make_unity_module(
            testdir,
            module,
            'test_same_name',
            f'foo.c:1:{unity_case}:PASS\n-------------------\n1 Tests 0 Failures 0 Ignored\nOK\n',
        )

    result = testdir.runpytest(*run_args, '--root-logdir=logs', '--junitxml=report.xml')

    result.assert_outcomes(passed=2)
    suite, cases = _junit_cases()
    assert suite.get('tests') == '2'
    distributed = '-n' in run_args
    assert sorted((case.get('name'), case.get('classname')) for case in cases) == [
        ('unity_first', 'test_first' if distributed else None),
        ('unity_second', 'test_second' if distributed else None),
    ]
    assert sorted(
        case.get('name') for path in Path('logs').rglob('dut.xml') for case in ET.parse(path).iter('testcase')
    ) == ['unity_first', 'unity_second']


@pytest.mark.parametrize('use_xdist', [False, pytest.param(True, marks=xdist_only)])
def test_unity_junit_shared_display_name_within_module(testdir, use_xdist):
    testdir.makeconftest(
        """\
import pytest

@pytest.fixture
def test_case_name(record_xml_attribute):
    record_xml_attribute('name', 'shared')
    return 'shared'
"""
    )
    testdir.makepyfile(
        test_shared="""\
import pytest

@pytest.mark.parametrize('app_path', ['first', 'second'], indirect=True)
def test_shared(dut, app_path, record_property):
    record_property('public_property', app_path)
    dut.write(f'foo.c:1:unity_{app_path}:PASS\\n-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n')
    dut.expect_unity_test_output()
"""
    )

    result = testdir.runpytest(
        *_run_args(use_xdist), '--junitxml=report.xml', '--junit-prefix=esp', '--unity-test-report-mode=merge'
    )

    result.assert_outcomes(passed=2)
    suite, cases = _junit_cases()
    assert suite.get('tests') == '2'
    assert sorted((case.get('name'), Path(case.attrib['app_path']).name) for case in cases) == [
        ('shared', 'first'),
        ('shared', 'second'),
        ('unity_first', 'first'),
        ('unity_second', 'second'),
    ]
    python_cases = [case for case in cases if case.get('is_unity_case') == '0']
    assert [case.get('classname') for case in python_cases] == ['esp.test_shared'] * 2
    for case in python_cases:
        assert [(prop.get('name'), prop.get('value')) for prop in case.findall('properties/property')] == [
            ('public_property', Path(case.attrib['app_path']).name),
        ]


@xdist_only
def test_unity_junit_dist_each_keeps_results_from_both_workers(testdir):
    testdir.makepyfile(
        """\
def test_repeated_nodeid(dut, worker_id, record_property):
    record_property('worker', worker_id)
    dut.write(f'foo.c:1:unity_{worker_id}:PASS\\n-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n')
    dut.expect_unity_test_output()
"""
    )

    result = testdir.runpytest(
        *_run_args(True), '--dist=each', '--junitxml=report.xml', '--unity-test-report-mode=merge'
    )

    result.assert_outcomes(passed=2)
    suite, cases = _junit_cases()
    assert suite.get('tests') == '2'
    unity_cases = [case for case in cases if case.get('is_unity_case') == '1']
    assert sorted(case.get('name') for case in unity_cases) == ['unity_gw0', 'unity_gw1']
    assert {case.get('pytest_embedded_test_case') for case in unity_cases} == {'test_repeated_nodeid'}
    parents = [case for case in cases if case.get('is_unity_case') == '0']
    assert len(parents) == 2
    assert sorted(
        (prop.get('name'), prop.get('value')) for case in parents for prop in case.findall('properties/property')
    ) == [('worker', 'gw0'), ('worker', 'gw1')]


@pytest.mark.parametrize('use_xdist', [False, pytest.param(True, marks=xdist_only)])
@pytest.mark.parametrize('mode', ['merge', 'replace'])
def test_unity_junit_preserves_unrelated_python_cases_and_counts(testdir, use_xdist, mode):
    _make_unity_module(testdir, 'test_device', 'test_device', PASSING_UNITY_OUTPUT)
    testdir.makepyfile(
        test_python="""\
import pytest

@pytest.fixture
def bad_teardown():
    yield
    raise RuntimeError('Python teardown failed')

def test_python_fails(record_property, bad_teardown):
    record_property('origin', 'python')
    pytest.fail('Python call failed')

def test_python_passes():
    pass

@pytest.fixture
def skip_in_setup():
    pytest.skip('no device needed')

def test_python_skips(skip_in_setup):
    pass
"""
    )

    result = testdir.runpytest(*_run_args(use_xdist), '--junitxml=report.xml', '--unity-test-report-mode', mode)

    result.assert_outcomes(passed=2, failed=1, skipped=1, errors=1)
    suite, cases = _junit_cases()
    assert {key: suite.get(key) for key in ('tests', 'failures', 'errors', 'skipped')} == {
        'tests': '5',
        'failures': '1',
        'errors': '1',
        'skipped': '1',
    }

    python_cases = [case for case in cases if case.get('classname') == 'test_python']
    assert sorted(case.get('name') for case in python_cases) == [
        'test_python_fails',
        'test_python_fails',
        'test_python_passes',
        'test_python_skips',
    ]
    assert all(case.get('is_unity_case') is None for case in python_cases)
    for tag, message in [('failure', 'Python call failed'), ('error', 'Python teardown failed')]:
        (case,) = [case for case in python_cases if case.find(tag) is not None]
        assert message in case.find(tag).get('message')
        assert case.get('file') == 'test_python.py'
        assert [(prop.get('name'), prop.get('value')) for prop in case.findall('properties/property')] == [
            ('origin', 'python'),
        ]
    (skipped,) = [case.find('skipped') for case in python_cases if case.get('name') == 'test_python_skips']
    assert skipped.get('message') == 'no device needed'
    assert sorted(case.get('name') for case in cases if case.get('is_unity_case') == '1') == [
        'unity_pass_a',
        'unity_pass_b',
    ]
    assert [case.get('name') for case in cases if case.get('is_unity_case') == '0'] == (
        ['test_device'] if mode == 'merge' else []
    )


@xdist_only
def test_xdist_xunit2_preserves_unicode_and_xml_characters(testdir):
    testdir.makepyprojecttoml('[tool.pytest.ini_options]\njunit_family = "xunit2"\n')
    testdir.makeconftest(
        """\
import pytest

@pytest.fixture
def test_case_name():
    return 'Révision & Ω'

def pytest_custom_unity_case_name(item, case_name):
    return f'{case_name} <ready> & Ω'
"""
    )
    testdir.makepyfile(
        """\
import pytest

@pytest.mark.parametrize('variant', [0], ids=['rév & <A> [Ω]'])
def test_unicode(dut, variant, record_property):
    record_property('label', 'ready & <running> Ω')
    dut.write(
        'TEST(group, unity)literal &lt; plus <ready> & Ω\\n'
        'foo.c:1::PASS\\n-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n'
    )
    dut.expect_unity_test_output()
"""
    )

    result = testdir.runpytest(
        *_run_args(True), '--junitxml=report.xml', '--junit-prefix=esp', '--unity-test-report-mode=merge'
    )

    result.assert_outcomes(passed=1)
    suite, (parent, child) = _junit_cases()
    assert suite.get('tests') == '1'
    assert parent.get('classname', '').startswith('esp.')
    assert parent.get('name') == 'Révision & Ω'
    assert set(parent.attrib) == {'classname', 'name', 'time', 'is_unity_case'}
    assert [(prop.get('name'), prop.get('value')) for prop in parent.findall('properties/property')] == [
        ('label', 'ready & <running> Ω'),
    ]
    assert child.get('name') == 'unity <ready> & Ω'
    assert child.get('classname') == parent.get('classname')
    assert child.get('pytest_embedded_test_case') == parent.get('name')
    assert child.findtext('system-out') == 'literal &lt; plus <ready> & Ω'


@xdist_only
def test_xdist_custom_test_case_name_fixture(testdir):
    testdir.makeconftest(
        """\
import pytest

@pytest.fixture
def test_case_name(request):
    return f'custom.{request.node.callspec.params["case_index"]}'

@pytest.fixture(autouse=True)
def rename_junit_case(test_case_name, record_xml_attribute):
    record_xml_attribute('name', test_case_name)
"""
    )
    testdir.makepyfile(
        f"""\
import pytest

@pytest.mark.parametrize('case_index', range(4))
def test_custom_name(dut, case_index):
    dut.write({PASSING_UNITY_OUTPUT!r})
    dut.expect_unity_test_output()
"""
    )

    result = testdir.runpytest(
        '-n',
        '2',
        '--max-worker-restart=0',
        '--junitxml',
        'report.xml',
        '--unity-test-report-mode',
        'merge',
    )

    result.assert_outcomes(passed=4)
    _, cases = _junit_cases()
    unity_cases = [case for case in cases if case.get('is_unity_case') == '1']
    python_cases = [case for case in cases if case.get('is_unity_case') == '0']
    expected_names = {f'custom.{index}' for index in range(4)}
    assert {case.get('name') for case in python_cases} == expected_names
    assert {case.get('app_path') for case in python_cases} == {str(testdir.tmpdir)}
    assert {case.get('pytest_embedded_test_case') for case in unity_cases} == expected_names


@xdist_only
def test_unity_junit_multi_dut_xdist(testdir):
    root = Path(str(testdir.tmpdir))
    first = root / 'components' / 'first'
    second = root / 'components' / 'second'
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    testdir.makepyprojecttoml(
        """\
[tool.pytest.ini_options]
junit_path_relative_to_root = true
junit_family = "xunit1"
"""
    )
    testdir.makeconftest(
        """\
def pytest_custom_unity_case_name(item, case_name):
    return 'renamed_' + case_name.removesuffix('_left').removesuffix('_right')
"""
    )
    dut0_output = """\
TEST(group, unity_shared_left)foo.c:100::FAIL:First DUT failed <1
TEST(group, unity_dut0)foo.c:101::PASS
-------------------
2 Tests 1 Failures 0 Ignored
FAIL
"""
    dut1_output = """\
TEST(group, unity_shared_right)foo.c:100::FAIL:Second DUT failed & retry
TEST(group, unity_dut1)foo.c:102::PASS
-------------------
2 Tests 1 Failures 0 Ignored
FAIL
"""
    app_paths_arg = f'{first}|{second}'
    body = f"""\
import pytest

@pytest.mark.parametrize('count', [2], indirect=True)
@pytest.mark.parametrize('app_path', [pytest.param({app_paths_arg!r}, id='multi')], indirect=True)
def test_same_name(dut):
    dut[0].write({dut0_output!r})
    dut[1].write({dut1_output!r})
    dut[0].expect_unity_test_output()
    dut[1].expect_unity_test_output()
"""
    testdir.makepyfile(test_one=body, test_two=body)

    result = testdir.runpytest(
        *_run_args(True),
        '--dist=loadfile',
        '--junitxml',
        'report.xml',
    )

    result.assert_outcomes(failed=2)
    suite, cases = _junit_cases()
    unity_cases = [case for case in cases if case.get('is_unity_case') == '1']
    assert len(unity_cases) == 6
    assert suite.get('tests') == '6'
    assert suite.get('failures') == '2'
    assert {case.get('pytest_embedded_test_case') for case in unity_cases} == {'test_same_name[multi-2]'}
    for module_name in ('test_one', 'test_two'):
        by_name = {case.get('name'): case for case in unity_cases if case.get('classname') == module_name}
        assert set(by_name) == {'renamed_unity_shared', 'renamed_unity_dut0', 'renamed_unity_dut1'}
        assert by_name['renamed_unity_shared'].get('app_path') == 'components/first|components/second'
        failure = by_name['renamed_unity_shared'].find('failure')
        assert failure is not None
        assert failure.get('message') == 'First DUT failed <1. Second DUT failed & retry'
        assert by_name['renamed_unity_dut0'].get('app_path') == 'components/first'
        assert by_name['renamed_unity_dut1'].get('app_path') == 'components/second'


@xdist_only
def test_xdist_unity_case_name_with_path_separator(testdir):
    testdir.makepyfile(
        """\
import pytest

@pytest.mark.parametrize('app_path', [pytest.param('app', id='nested/app')], indirect=True)
def test_unity(dut):
    dut.write('foo.c:1:unity_case:PASS\\n-------------------\\n1 Tests 0 Failures 0 Ignored\\nOK\\n')
    dut.expect_unity_test_output()
"""
    )

    result = testdir.runpytest(
        '-n',
        '2',
        '--max-worker-restart=0',
        '--junitxml',
        'report.xml',
    )

    result.assert_outcomes(passed=1)
    suite, cases = _junit_cases()
    assert suite.get('tests') == '1'
    assert [(case.get('name'), case.get('pytest_embedded_test_case')) for case in cases] == [
        ('unity_case', 'test_unity[nested/app]')
    ]


@pytest.mark.parametrize('use_xdist', [False, pytest.param(True, marks=xdist_only)])
def test_unity_junit_only_second_dut_reports(testdir, use_xdist):
    testdir.makepyfile(
        """\
import pytest

@pytest.mark.parametrize('count', [2], indirect=True)
def test_partial_dut_output(dut):
    dut[1].testsuite.add_unity_test_cases('first.c:1:repeated:PASS\\nsecond.c:2:repeated:PASS')
"""
    )

    result = testdir.runpytest(*_run_args(use_xdist), '--root-logdir=logs', '--junitxml=report.xml')

    result.assert_outcomes(passed=1)
    suite, cases = _junit_cases()
    assert suite.get('tests') == '2'
    assert [(case.get('name'), case.get('file'), case.get('line')) for case in cases] == [
        ('repeated', 'first.c', '1'),
        ('repeated', 'second.c', '2'),
    ]
    assert [path.name for path in Path('logs').rglob('dut*.xml')] == ['dut-1.xml']


@xdist_only
def test_xdist_custom_unity_case_name_and_relative_paths(testdir, monkeypatch):
    root = Path(str(testdir.tmpdir))
    monkeypatch.setenv('IDF_PATH', str(root))
    app_dir = root / 'components' / 'app'
    (app_dir / 'build').mkdir(parents=True)
    source_file = app_dir / 'main' / 'test_console.c'
    source_file.parent.mkdir(parents=True)
    source_file.write_text('void test_console(void) {}\n')
    testdir.makepyprojecttoml(
        """\
[tool.pytest.ini_options]
junit_path_relative_to_root = true
junit_family = "xunit1"
"""
    )
    testdir.makeconftest(
        """\
def pytest_custom_unity_case_name(item, case_name):
    return f'{item.name}::{case_name}'
"""
    )
    unity_output = (
        '../main/test_console.c:10:from_build:PASS\n'
        '/IDF/components/app/main/test_console.c:20:from_idf:PASS\n'
        '-------------------\n'
        '2 Tests 0 Failures 0 Ignored\n'
        'OK\n'
    )
    testdir.makepyfile(
        f"""\
import pytest
from pytest_embedded import DutFactory

@pytest.mark.parametrize('app_path', [pytest.param({str(app_dir)!r}, id='app')], indirect=True)
def test_unity_paths(dut):
    dut.write({unity_output!r})
    dut.expect_unity_test_output()

def test_factory_unity():
    dut = DutFactory.create()
    dut.testsuite.add_unity_test_cases('foo.c:1:factory_case:PASS')
"""
    )

    result = testdir.runpytest(
        '-n',
        '2',
        '--max-worker-restart=0',
        '--junitxml',
        'report.xml',
    )

    result.assert_outcomes(passed=2)
    _, cases = _junit_cases()
    assert sorted((case.get('name'), case.get('app_path'), case.get('file')) for case in cases) == sorted(
        [
            ('test_unity_paths[app]::from_build', 'components/app', 'components/app/main/test_console.c'),
            ('test_unity_paths[app]::from_idf', 'components/app', 'components/app/main/test_console.c'),
            ('test_factory_unity::factory_case', None, 'foo.c'),
        ]
    )


@xdist_only
@pytest.mark.parametrize('junit_family', ['xunit1', 'xunit2'])
def test_xdist_python_app_path_junit_attrs(testdir, junit_family):
    root = Path(str(testdir.tmpdir))
    inside = str(root / 'components' / 'first')
    second = str(root / 'components' / 'second')
    outside = str(root.parent / (root.name + '-other') / 'app')
    testdir.makepyprojecttoml(
        f"""\
[tool.pytest.ini_options]
junit_path_relative_to_root = true
junit_family = {junit_family!r}
"""
    )
    testdir.makepyfile(
        f"""\
import pytest

@pytest.mark.parametrize(
    'app_path',
    [{inside!r}, {outside!r}, 'relative/app'],
    ids=['inside', 'outside', 'relative/app'],
    indirect=True,
)
def test_single_dut(app_path):
    assert app_path

@pytest.mark.parametrize('count', [2], indirect=True)
@pytest.mark.parametrize(
    'app_path',
    [{f'{inside}|{second}'!r}, {f'{inside}|{outside}'!r}],
    ids=['inside-second', 'inside-outside'],
    indirect=True,
)
def test_multi_dut(app_path):
    assert len(app_path) == 2
"""
    )

    result = testdir.runpytest(
        '-n',
        '2',
        '--max-worker-restart=0',
        '--junit-prefix',
        'esp',
        '--junitxml',
        'report.xml',
    )

    result.assert_outcomes(passed=5)
    _, cases = _junit_cases()
    app_paths = {case.get('name'): case.get('app_path') for case in cases}
    if junit_family == 'xunit1':
        assert app_paths == {
            'test_single_dut[inside]': 'components/first',
            'test_single_dut[outside]': outside,
            'test_single_dut[relative/app]': 'relative/app',
            'test_multi_dut[inside-second-2]': 'components/first|components/second',
            'test_multi_dut[inside-outside-2]': f'components/first|{outside}',
        }
    else:
        assert all(value is None for value in app_paths.values())


@pytest.mark.parametrize(
    'use_xdist',
    [
        False,
        pytest.param(True, marks=xdist_only),
    ],
)
def test_unity_junit_rerun_does_not_duplicate_report(testdir, use_xdist):
    testdir.makepyfile(
        f"""\
from pathlib import Path

def test_flaky(dut):
    marker = Path('attempted')
    output = {PASSING_UNITY_OUTPUT!r} if marker.exists() else {MIXED_UNITY_OUTPUT!r}
    marker.touch()
    dut.write(output)
    dut.expect_unity_test_output()
"""
    )

    result = testdir.runpytest(
        *_run_args(use_xdist),
        '--reruns',
        '1',
        '--junitxml',
        'report.xml',
    )

    outcomes = result.parseoutcomes()
    assert outcomes['passed'] == 1
    assert outcomes['rerun'] == 1
    suite, cases = _junit_cases()
    assert [case.get('name') for case in cases] == ['unity_pass_a', 'unity_pass_b']
    assert suite.get('tests') == '2'
    assert suite.get('failures') == '0'


@pytest.mark.parametrize('use_xdist', [False, pytest.param(True, marks=xdist_only)])
def test_unity_junit_rerun_without_unity_does_not_reuse_reports(testdir, use_xdist):
    testdir.makepyfile(
        """\
from pathlib import Path

import pytest

def test_flaky(dut):
    marker = Path('first-attempt')
    if not marker.exists():
        marker.touch()
        dut.testsuite.add_unity_test_cases('foo.c:1:stale_unity:PASS')
        pytest.fail('rerun without Unity output')
"""
    )

    result = testdir.runpytest(*_run_args(use_xdist), '--reruns=1', '--junitxml=report.xml')

    outcomes = result.parseoutcomes()
    assert outcomes.get('passed') == outcomes.get('rerun') == 1
    suite, cases = _junit_cases()
    assert suite.get('tests') == '1'
    # Some pytest versions retain a Python testcase for each attempt.
    assert {case.get('name') for case in cases} == {'test_flaky'}
    assert all(case.find('properties') is None for case in cases)


@xdist_only
def test_xdist_rerun_recovers_from_fixture_setup_failure(testdir):
    testdir.makeconftest(
        """\
from pathlib import Path

import pytest

@pytest.fixture
def transient_fixture():
    marker = Path('setup-attempted')
    if not marker.exists():
        marker.touch()
        pytest.fail('simulated transient setup failure')
    yield object()
"""
    )
    testdir.makepyfile(
        """\
def test_after_setup_rerun(transient_fixture):
    assert transient_fixture is not None
"""
    )

    result = testdir.runpytest('-n', '1', '--max-worker-restart=0', '--reruns', '1')

    outcomes = result.parseoutcomes()
    assert outcomes['passed'] == 1
    assert outcomes['rerun'] == 1


@xdist_only
def test_xdist_without_junitxml(testdir):
    _make_unity_module(testdir, 'test_one', 'test_one', PASSING_UNITY_OUTPUT)
    _make_unity_module(testdir, 'test_two', 'test_two', PASSING_UNITY_OUTPUT)

    result = testdir.runpytest('-n', '2', '--max-worker-restart=0')

    result.assert_outcomes(passed=2)


@xdist_only
def test_xdist_unity_worker_xml_can_disappear_before_sessionfinish(testdir):
    testdir.makeconftest(
        """\
from pathlib import Path

import pytest

@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session):
    if hasattr(session.config, 'workerinput'):
        for path in Path('worker-logs').rglob('dut.xml'):
            path.unlink()
"""
    )
    _make_unity_module(testdir, 'test_unity', 'test_unity', PASSING_UNITY_OUTPUT)

    result = testdir.runpytest('-n', '1', '--root-logdir=worker-logs', '--junitxml=report.xml')

    result.assert_outcomes(passed=1)
    _, cases = _junit_cases()
    assert [case.get('name') for case in cases] == ['unity_pass_a', 'unity_pass_b']
    assert not list(Path('worker-logs').rglob('dut.xml'))
    assert list(Path('worker-logs').rglob('dut.log'))


@xdist_only
def test_xdist_stress_many_workers_produces_complete_junit(testdir):
    expected_output = {}
    for index in range(STRESS_TESTS):
        case_name = f'stress_{index:03d}'
        case_output = f'worker-output-{index:03d}'
        expected_output[case_name] = case_output
        _make_unity_module(
            testdir,
            f'test_{case_name}',
            f'test_{case_name}',
            f"""\
TEST(group, {case_name}){case_output}
foo.c:100::PASS
-------------------
1 Tests 0 Failures 0 Ignored
OK
""",
        )

    result = testdir.runpytest(
        '-n',
        str(STRESS_WORKERS),
        '--max-worker-restart=0',
        '--junitxml',
        'report.xml',
    )

    result.assert_outcomes(passed=STRESS_TESTS)
    output = result.stdout.str()
    assert f'created: {STRESS_WORKERS}/{STRESS_WORKERS} workers' in output
    assert f'{STRESS_WORKERS} workers [{STRESS_TESTS} items]' in output

    suite, cases = _junit_cases()
    assert suite.get('tests') == str(STRESS_TESTS)
    assert suite.get('failures') == '0'
    assert suite.get('skipped') == '0'
    assert suite.get('errors') == '0'
    assert [case.get('name') for case in cases] == sorted(expected_output)

    for case in cases:
        assert case.get('is_unity_case') == '1'
        assert case.get('pytest_embedded_test_case') == f'test_{case.get("name")}'
        system_out = case.find('system-out')
        assert system_out is not None
        assert system_out.text == expected_output[case.get('name')]


@pytest.mark.parametrize(
    'use_xdist',
    [
        False,
        pytest.param(True, marks=xdist_only),
    ],
)
def test_unity_junit_teardown_error_keeps_consistent_suite_counts(testdir, use_xdist):
    testdir.makepyfile(
        f"""\
import pytest

@pytest.fixture
def bad_teardown():
    yield
    raise RuntimeError('teardown failure')

def test_fail_and_teardown_error(dut, bad_teardown):
    dut.write({MIXED_UNITY_OUTPUT!r})
    dut.expect_unity_test_output()
"""
    )

    result = testdir.runpytest(
        *_run_args(use_xdist),
        '--junitxml',
        'report.xml',
    )

    result.assert_outcomes(failed=1, errors=1)
    suite, cases = _junit_cases()
    assert len(cases) == 3
    assert suite.get('tests') == '3'
    assert suite.get('failures') == '1'
    assert suite.get('skipped') == '1'
    assert suite.get('errors') == '0'
