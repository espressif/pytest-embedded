import os
import shutil
import sys
import textwrap
from re import Pattern

import pytest
from _pytest.config import Config
from _pytest.fixtures import FixtureRequest
from _pytest.legacypath import Testdir

pytest_plugins = [
    'pytester',
]


@pytest.fixture(autouse=True)
def copy_fixtures(request: FixtureRequest):
    if 'testdir' not in request.fixturenames:
        yield
        return

    testdir: Testdir = request.getfixturevalue('testdir')
    fixture_dir = os.path.join(os.path.dirname(__file__), 'tests', 'fixtures')
    for item in os.listdir(fixture_dir):
        if item == '__pycache__':
            continue

        if os.path.isfile(os.path.join(fixture_dir, item)):
            shutil.copy(os.path.join(fixture_dir, item), os.path.join(str(testdir.tmpdir), item))
        else:
            shutil.copytree(os.path.join(fixture_dir, item), os.path.join(str(testdir.tmpdir), item))

    testdir.makepyprojecttoml(
        textwrap.dedent("""
        [tool.pytest.ini_options]
        filterwarnings = "ignore:FutureWarning"
        junit_family = "xunit1"
    """)
    )

    yield


@pytest.fixture()
def copy_mock_esp_idf(testdir: Testdir):
    esp_idf = os.path.join(os.path.dirname(__file__), 'tests', 'esp-idf')
    for item in os.listdir(esp_idf):
        if os.path.isfile(os.path.join(esp_idf, item)):
            shutil.copy(os.path.join(esp_idf, item), os.path.join(str(testdir.tmpdir), item))
        else:
            shutil.copytree(os.path.join(esp_idf, item), os.path.join(str(testdir.tmpdir), item))

    yield


@pytest.fixture(autouse=True)
def cache_file_remove(cache_dir):
    yield
    _cache_file_path = os.path.join(cache_dir, 'port_target_cache')
    if os.path.exists(_cache_file_path):
        os.remove(_cache_file_path)


@pytest.fixture
def first_index_of_messages():
    def _fake(_pattern: Pattern, _messages: list[str], _start: int = 0) -> int:
        for i, _message in enumerate(_messages):
            if _pattern.match(_message) and i >= _start:
                return i

        raise AssertionError(f'Not found {_pattern.pattern}')

    return _fake


@pytest.fixture(autouse=True)
def temp_disable_packages(monkeypatch, request: FixtureRequest):
    temp_marker = request.node.get_closest_marker('temp_disable_packages')
    if not temp_marker:
        return

    packages = temp_marker.args
    for pkg in packages:
        monkeypatch.setitem(sys.modules, pkg, None)
    for name in list(sys.modules):
        if name in packages or name.split('.')[0] in packages:
            monkeypatch.setitem(sys.modules, name, None)


def pytest_configure(config: Config) -> None:
    for name, description in {'temp_disable_packages': 'disable packages in function scope'}.items():
        config.addinivalue_line('markers', f'{name}: {description}')
