import enum
import logging
import os
import re
import xml.etree.ElementTree as ET
from copy import deepcopy
from functools import reduce
from pathlib import Path
from typing import Any, AnyStr, NamedTuple
from xml.sax.saxutils import escape

import pytest

from .utils import relative_to_project_root, to_str

UNITY_BASIC_REGEX = re.compile(
    #        foo.c:          100:        test_case:                FAIL           :Expected 2 was 1
    r'(?P<file>.+):(?P<line>\d+):(?P<name>[^\r\n]+):(?P<result>PASS|FAIL|IGNORE)(?::(?P<message>.+))?'
)

UNITY_FIXTURE_REGEX = re.compile(
    # TEST (        group_name,         case_name )             stdout
    r'TEST\((?P<group>[^\s,]+), (?P<name>[^\r\n)]+)\)(?P<stdout>[\S\s]*?)'
    #           foo.c:          100::                  FAIL           : Expected 2 was 1
    r'(?:(?P<file>.+):(?P<line>\d+)::)?(?P<result>PASS|FAIL|IGNORE)(?::(?P<message>.+))?'
)

UNITY_SUMMARY_LINE_REGEX = re.compile(
    rb'^[-]+\s*(\d+) Tests (\d+) Failures (\d+) Ignored\s*(?P<result>OK|FAIL)',
    re.MULTILINE,
)

# https://www.w3.org/TR/xml11/#NT-Char
# https://www.w3.org/TR/xml11/#NT-RestrictedChar
_avoid_compatibility_chars = [
    (0x00, 0x08),
    (0x0B, 0x0C),
    (0x0E, 0x1F),
    (0x7F, 0x84),
    (0x86, 0x9F),
    (0xFDD0, 0xFDDF),
    (0xFFFE, 0xFFFF),
    (0x1FFFE, 0x1FFFF),
    (0x2FFFE, 0x2FFFF),
    (0x3FFFE, 0x3FFFF),
    (0x4FFFE, 0x4FFFF),
    (0x5FFFE, 0x5FFFF),
    (0x6FFFE, 0x6FFFF),
    (0x7FFFE, 0x7FFFF),
    (0x8FFFE, 0x8FFFF),
    (0x9FFFE, 0x9FFFF),
    (0xAFFFE, 0xAFFFF),
    (0xBFFFE, 0xBFFFF),
    (0xCFFFE, 0xCFFFF),
    (0xDFFFE, 0xDFFFF),
    (0xEFFFE, 0xEFFFF),
    (0xFFFFE, 0xFFFFF),
    (0x10FFFE, 0x10FFFF),
]
ILLEGAL_XML_CHAR_REGEX = re.compile(
    f'[{"".join([f"{chr(lower)}-{chr(upper)}" for lower, upper in _avoid_compatibility_chars])}]'
)


def escape_illegal_xml_chars(s: str) -> str:
    return ILLEGAL_XML_CHAR_REGEX.sub('', s)


def escape_dict_value(d: dict[str, Any]) -> dict[str, str]:
    escaped_dict = {}
    for k, v in d.items():
        escaped_dict[k] = escape(str(v))

    return escaped_dict


class TestFormat(enum.Enum):
    BASIC = 0
    FIXTURE = 1


class UnityTestReportMode(str, enum.Enum):
    REPLACE = 'replace'
    MERGE = 'merge'


class UnityCase(NamedTuple):
    name: str
    result: str


UnityCasesStashKey = pytest.StashKey[list[UnityCase]]()


class TestCase:
    def __init__(self, name: str, result: str, **kwargs):
        self.name = name
        self.result = result
        if self.result not in ['PASS', 'FAIL', 'IGNORE']:
            raise ValueError('Unity test case result should be one of "PASS", "FAIL", "IGNORE"')

        self.attrs = kwargs

        self._xml = None

    def to_xml(self) -> ET.Element:
        if self._xml:
            return self._xml

        message = self.attrs.pop('message', '').strip()
        stdout = self.attrs.pop('stdout', '').strip()

        sub_attrs = {}
        text = None
        if message and stdout:
            sub_attrs = {'message': message}
            text = stdout
        elif message:
            sub_attrs = {'message': message}
        elif stdout:
            if self.result == 'FAIL':
                sub_attrs = {'message': stdout}
            else:
                text = stdout

        child = None
        if self.result == 'FAIL':
            child = ET.Element('failure', attrib=escape_dict_value(sub_attrs))
            if text:
                child.text = escape(text)
        elif self.result == 'IGNORE':
            child = ET.Element('skipped', attrib=escape_dict_value(sub_attrs))
            if text:
                child.text = escape(text)
        else:
            if sub_attrs or text:
                child = ET.Element('system-out', attrib=escape_dict_value(sub_attrs))
                if text:
                    child.text = escape(text)

        attrs = deepcopy(self.attrs)
        attrs['name'] = self.name
        testcase = ET.Element('testcase', attrib=escape_dict_value(attrs))
        if child is not None:
            testcase.append(child)

        self._xml = testcase
        return self._xml


class TestSuite:
    def __init__(self, name: str | None = None, **kwargs):
        # required
        self.name = name or kwargs.pop('name')  # may overwrite later

        # default stats
        self.attrs: dict[str, Any] = {
            'errors': 0,
            'failures': 0,
            'skipped': 0,
            'tests': 0,
        }
        self.attrs.update(kwargs)

        self.testcases: list[TestCase] = []

        self._xml = None

    @property
    def failed_cases(self) -> list[TestCase]:
        return [case for case in self.testcases if case.result == 'FAIL']

    def add_unity_test_cases(self, s: AnyStr, additional_attrs: dict[str, Any] | None = None) -> None:
        s = to_str(s)

        # check format
        check = UNITY_FIXTURE_REGEX.search(s)
        if check:
            regex = UNITY_FIXTURE_REGEX
        else:
            regex = UNITY_BASIC_REGEX

        # real parsing
        res = regex.finditer(s)
        for item in res:
            attrs = {k: v for k, v in item.groupdict().items() if v is not None}

            if additional_attrs:
                attrs.update(additional_attrs)

            testcase = TestCase(**attrs)
            self.testcases.append(testcase)
            if testcase.result == 'FAIL':
                self.attrs['failures'] += 1
            elif testcase.result == 'IGNORE':
                self.attrs['skipped'] += 1

            self.attrs['tests'] += 1

        if not self.testcases:
            raise ValueError(f'unity test case not found, buffer:\n{s}')

    def to_xml(self) -> ET.Element:
        if self._xml:
            return self._xml

        attrs = deepcopy(self.attrs)
        attrs['name'] = self.name

        testsuite = ET.Element('testsuite', attrib=escape_dict_value(self.attrs))
        if not self.testcases:
            raise ValueError('No test cases found!')

        for case in self.testcases:
            testsuite.append(case.to_xml())

        self._xml = testsuite
        return self._xml

    def dump(self, path: str, *, project_root: Path | None = None, build_path: str | None = None) -> None:
        xml = self.to_xml()
        # No root-relative setting: preserve raw file="../main/test.c" and absolute app_path.
        if project_root:
            for case in xml.findall('testcase'):
                # Raw fixture-style output may omit file entirely; only located cases can be rebased.
                if source_file := case.get('file'):
                    source_path = Path(source_file)
                    # Raw /IDF/components/... is absolute but synthetic; /builds/... may be real.
                    if source_path.is_absolute():
                        # Only IDF_PATH tells us where that synthetic prefix lives on this machine.
                        if idf_path := os.environ.get('IDF_PATH'):
                            try:
                                source_path = Path(idf_path) / source_path.relative_to('/IDF')
                            except ValueError:
                                pass
                    # CI can instead embed ../main/test.c, relative to this DUT's build directory.
                    elif build_path:
                        source_path = (Path(build_path) / source_path).resolve()
                        # A missing source gives us no evidence that this is the right directory.
                        if not source_path.is_file():
                            source_path = Path(source_file)
                    # Leave unresolved or external paths alone; only rebase known in-project locations.
                    if relative := relative_to_project_root(source_path, project_root):
                        case.set('file', relative)
                # Raw app_path may be absent, one absolute app, or "<app1>|<app2>".
                if app_path := case.get('app_path'):
                    paths = []
                    for source in app_path.split('|'):
                        # Relative app paths are already report-ready; rebase absolute ones separately.
                        if relative := relative_to_project_root(source, project_root):
                            source = relative
                        paths.append(source)
                    case.set('app_path', '|'.join(paths))
        with open(path, 'w') as fw:
            fw.write(escape_illegal_xml_chars(ET.tostring(xml, encoding='unicode')))


class JunitMerger:
    SUB_JUNIT_FILENAME = 'dut.xml'
    # multi-dut junit reports should be dut-[INDEX].xml

    def __init__(self, main_junit: str | None, unity_test_report_mode: str | None = None) -> None:
        self.junit_path = main_junit
        self.unity_test_report_mode = unity_test_report_mode or UnityTestReportMode.REPLACE.value

        self._junit = None

        self.failed = False

    @property
    def junit(self) -> ET.ElementTree:
        if self._junit:
            return self._junit

        self._junit = ET.parse(self.junit_path)
        return self._junit

    @staticmethod
    def _int_add(*args) -> str:
        return reduce(lambda a, b: str(int(a) + int(b)), args)

    def _find_testcases(self, name: str) -> tuple[ET.Element | None, list[ET.Element]]:
        root = self.junit.getroot()
        suites = [root] if root.tag == 'testsuite' else list(root.findall('.//testsuite'))
        for suite in suites:
            cases = [case for case in suite.findall('testcase') if case.attrib.get('name') == name]
            if cases:
                return suite, cases
        return None, []

    def apply_testcase_attrs(
        self,
        testcase_attrs: dict[tuple[str, str], dict[str, str]],
        write: bool = True,
    ) -> None:
        if not self.junit_path or not testcase_attrs:
            return

        updated = False
        for case in self.junit.getroot().findall('.//testcase'):
            key = (case.attrib.get('classname', ''), case.attrib.get('name', ''))
            if attrs := testcase_attrs.get(key):
                case.attrib.update(attrs)
                updated = True

        if write and updated:
            self.junit.write(self.junit_path)

    def merge(
        self,
        junit_files: list[str],
        session_tempdir: str,
        copy_parent_attrs: bool = False,
        test_case_name_aliases: dict[str, str] | None = None,
    ):
        if not self.junit_path:
            return

        # first round, merge the multi dut ones
        test_case_dir_sub_junit_files = {}
        for file in junit_files:
            if os.path.dirname(file) not in test_case_dir_sub_junit_files:
                test_case_dir_sub_junit_files[os.path.dirname(file)] = [file]
            else:
                test_case_dir_sub_junit_files[os.path.dirname(file)].append(file)

        _merged_multi_dut_junit_files = []
        for _dir, _junit_files in test_case_dir_sub_junit_files.items():
            merged_dut_junit_filepath = os.path.join(_dir, self.SUB_JUNIT_FILENAME)

            # multi-dut, multi junit files
            if len(_junit_files) > 1:
                merged_testsuite = ET.Element('testsuite')
                testcases = {}
                for _junit_file in _junit_files:
                    logging.debug(f'Merging {_junit_file} to {merged_dut_junit_filepath}')
                    for testcase in ET.parse(_junit_file).getroot().findall('testcase'):
                        name = testcase.get('name') or ''
                        if name not in testcases:
                            testcases[name] = testcase
                            merged_testsuite.append(testcase)
                            continue

                        existing_testcase = testcases[name]
                        existing_app_paths = existing_testcase.get('app_path', '')
                        if (app_path := testcase.get('app_path')) and app_path not in existing_app_paths.split('|'):
                            existing_testcase.set('app_path', '|'.join(filter(None, (existing_app_paths, app_path))))
                        for tag in ('failure', 'error', 'skipped'):
                            for incoming in testcase.findall(tag):
                                merged = existing_testcase.find(tag)
                                if merged is None:
                                    existing_testcase.append(incoming)
                                    continue

                                messages = [merged.get('message', ''), incoming.get('message', '')]
                                if tag == 'skipped':
                                    messages = [message for message in messages if message]
                                    if text := '\n'.join(filter(None, (merged.text, incoming.text))):
                                        merged.text = text
                                if messages:
                                    merged.set('message', '. '.join(messages))

                for testcase in testcases.values():
                    if testcase.find('failure') is not None or testcase.find('error') is not None:
                        for skipped in testcase.findall('skipped'):
                            testcase.remove(skipped)

                for attr, path in (
                    ('tests', 'testcase'),
                    ('failures', 'testcase/failure'),
                    ('errors', 'testcase/error'),
                    ('skipped', 'testcase/skipped'),
                ):
                    merged_testsuite.set(attr, str(len(merged_testsuite.findall(path))))
                ET.ElementTree(merged_testsuite).write(merged_dut_junit_filepath)
            # multi-dut, single junit file
            elif _junit_files[0] != merged_dut_junit_filepath:
                _junit_file = _junit_files[0]
                logging.debug(f'Rename {_junit_file} to {merged_dut_junit_filepath}')
                os.rename(_junit_file, merged_dut_junit_filepath)

            _merged_multi_dut_junit_files.append(merged_dut_junit_filepath)

        # second round, merge the test case junit report back to the main junit report
        for file in _merged_multi_dut_junit_files:
            logging.debug(f'Merging {file} to {self.junit_path}')
            merging_xml = ET.parse(file)
            merging_cases = merging_xml.findall('testcase')
            merging_parent = merging_xml.getroot()

            test_case_name = os.path.relpath(os.path.dirname(file), session_tempdir)
            junit_parent, junit_cases = self._find_testcases(test_case_name)
            if not junit_cases and test_case_name_aliases:
                pytest_case_name = test_case_name_aliases.get(test_case_name)
                if pytest_case_name:
                    junit_parent, junit_cases = self._find_testcases(pytest_case_name)
                    for case in junit_cases:
                        case.attrib['name'] = test_case_name
            if not junit_cases:
                self.junit.write('debug.xml')
                raise ValueError(f'Could\'t find test case {test_case_name}, dumped into "debug.xml" for debugging')

            junit_case = junit_cases[0]
            junit_case_errors = sum(case.find('error') is not None for case in junit_cases)
            junit_case_failures = sum(case.find('failure') is not None for case in junit_cases)
            junit_case_skipped = sum(case.find('skipped') is not None for case in junit_cases)
            junit_case_tests = max(1, junit_case_errors + junit_case_failures + junit_case_skipped)

            for case in junit_cases:
                case.attrib['is_unity_case'] = '0'
            if self.unity_test_report_mode == UnityTestReportMode.REPLACE.value:
                for case in junit_cases:
                    junit_parent.remove(case)

            for case in merging_cases:
                case.attrib['is_unity_case'] = '1'
                if copy_parent_attrs:
                    if parent_classname := junit_case.attrib.get('classname'):
                        case.attrib.setdefault('classname', parent_classname)
                    if parent_file := junit_case.attrib.get('file'):
                        case.attrib.setdefault('file', parent_file)
                    if parent_test_name := junit_case.attrib.get('name'):
                        case.attrib['pytest_embedded_test_case'] = parent_test_name
                junit_parent.append(case)

            junit_parent.attrib['errors'] = self._int_add(
                junit_parent.attrib['errors'], merging_parent.attrib['errors'], -junit_case_errors
            )
            junit_parent.attrib['failures'] = self._int_add(
                junit_parent.attrib['failures'],
                merging_parent.attrib['failures'],
                -junit_case_failures,
            )
            junit_parent.attrib['skipped'] = self._int_add(
                junit_parent.attrib['skipped'], merging_parent.attrib['skipped'], -junit_case_skipped
            )
            junit_parent.attrib['tests'] = self._int_add(
                junit_parent.attrib['tests'], merging_parent.attrib['tests'], -junit_case_tests
            )

            if int(junit_parent.attrib['failures']) > 0:
                self.failed = True

        self.junit.write(self.junit_path)
        logging.debug(f'Merged junit report dumped to {os.path.realpath(self.junit_path)}')
