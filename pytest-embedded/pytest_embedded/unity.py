import enum
import logging
import os
import re
import xml.etree.ElementTree as ET
from copy import deepcopy
from pathlib import Path
from typing import Any, AnyStr, NamedTuple, TypedDict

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


def _xml_attributes(attrs: dict[str, Any]) -> dict[str, str]:
    # ElementTree escapes XML metacharacters when it serializes the element.
    return {key: str(value) for key, value in attrs.items()}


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
            child = ET.Element('failure', attrib=_xml_attributes(sub_attrs))
        elif self.result == 'IGNORE':
            child = ET.Element('skipped', attrib=_xml_attributes(sub_attrs))
        elif sub_attrs or text:
            child = ET.Element('system-out', attrib=_xml_attributes(sub_attrs))

        attrs = deepcopy(self.attrs)
        attrs['name'] = self.name
        testcase = ET.Element('testcase', attrib=_xml_attributes(attrs))
        if child is not None:
            if text:
                child.text = text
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

        testsuite = ET.Element('testsuite', attrib=_xml_attributes(self.attrs))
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
        with open(path, 'w', encoding='utf-8') as fw:
            fw.write(escape_illegal_xml_chars(ET.tostring(xml, encoding='unicode')))


JUNIT_REPORT_ID = '_pytest_embedded_junit_report_id'


class JunitTestResult(TypedDict):
    display_name: str | None
    dut_xml: list[str]
    attrs: dict[str, str]


def _merge_dut_suites(suites: list[ET.Element]) -> ET.Element:
    if len(suites) == 1:
        return suites[0]

    merged_suite = ET.Element('testsuite')
    testcases: dict[str, ET.Element] = {}
    for suite in suites:
        for testcase in suite.findall('testcase'):
            name = testcase.get('name', '')
            if name not in testcases:
                testcases[name] = testcase
                merged_suite.append(testcase)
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
        merged_suite.set(attr, str(len(merged_suite.findall(path))))
    return merged_suite


class JunitMerger:
    def __init__(self, main_junit: str | None, unity_test_report_mode: str | None = None) -> None:
        self.junit_path = main_junit
        self.unity_test_report_mode = unity_test_report_mode or UnityTestReportMode.REPLACE.value

    @staticmethod
    def _index_testcases(
        root: ET.Element,
    ) -> tuple[dict[str, tuple[ET.Element, list[ET.Element]]], dict[ET.Element, int]]:
        suites = [root] if root.tag == 'testsuite' else list(root.findall('.//testsuite'))
        parents: dict[str, tuple[ET.Element, list[ET.Element]]] = {}
        test_counts: dict[ET.Element, int] = {}
        for suite in suites:
            cases = suite.findall('testcase')
            test_counts[suite] = len(cases)
            for case in cases:
                properties = case.find('properties')
                if properties is None:
                    continue
                marker = properties.find(f'property[@name="{JUNIT_REPORT_ID}"]')
                if marker is not None:
                    report_id = marker.attrib['value']
                    if report_id in parents:
                        # Pytest can emit several rows for one test (e.g. failure plus teardown error).
                        test_counts[suite] -= 1
                    parents.setdefault(report_id, (suite, []))[1].append(case)
                    properties.remove(marker)
                    if not len(properties):
                        case.remove(properties)
        return parents, test_counts

    def merge(
        self,
        results: dict[str, JunitTestResult],
        *,
        copy_parent_attrs: bool = False,
    ) -> None:
        if not self.junit_path:
            return

        # LogXML writes the Python cases as UTF-8 before this hook runs.
        with open(self.junit_path, encoding='utf-8') as report:
            root = ET.fromstring(escape_illegal_xml_chars(report.read()))
        parents, test_counts = self._index_testcases(root)
        # Workers can finish in any order; each key contains the full nodeid followed by the worker ID.
        for report_id, result in sorted(results.items()):
            if report_id not in parents:
                if result['dut_xml']:
                    logging.warning('Cannot find Python testcase for Unity result %s', report_id)
                continue

            junit_parent, junit_cases = parents[report_id]
            for case in junit_cases:
                case.attrib.update(result['attrs'])
            if not result['dut_xml']:
                continue

            merging_parent = _merge_dut_suites([ET.fromstring(xml) for xml in result['dut_xml']])

            junit_case = junit_cases[0]
            junit_case_errors = sum(case.find('error') is not None for case in junit_cases)
            junit_case_failures = sum(case.find('failure') is not None for case in junit_cases)
            junit_case_skipped = sum(case.find('skipped') is not None for case in junit_cases)
            test_counts[junit_parent] += int(merging_parent.attrib['tests']) - 1
            junit_parent.set('tests', str(test_counts[junit_parent]))

            for case in junit_cases:
                if result['display_name'] is not None:
                    case.set('name', result['display_name'])
                case.attrib['is_unity_case'] = '0'
                if self.unity_test_report_mode == UnityTestReportMode.REPLACE.value:
                    junit_parent.remove(case)

            for case in merging_parent.findall('testcase'):
                case.attrib['is_unity_case'] = '1'
                if copy_parent_attrs:
                    if parent_classname := junit_case.attrib.get('classname'):
                        case.attrib.setdefault('classname', parent_classname)
                    if parent_file := junit_case.attrib.get('file'):
                        case.attrib.setdefault('file', parent_file)
                    if parent_test_name := junit_case.attrib.get('name'):
                        case.attrib['pytest_embedded_test_case'] = parent_test_name
                junit_parent.append(case)

            for attr, replaced in (
                ('errors', junit_case_errors),
                ('failures', junit_case_failures),
                ('skipped', junit_case_skipped),
            ):
                total = int(junit_parent.attrib[attr]) + int(merging_parent.attrib[attr]) - replaced
                junit_parent.set(attr, str(total))

        ET.ElementTree(root).write(self.junit_path, encoding='utf-8', xml_declaration=True)
        logging.debug(f'Merged junit report dumped to {os.path.realpath(self.junit_path)}')
