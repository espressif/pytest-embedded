import contextlib
import functools
import logging
import os
import os.path
import re
from collections.abc import Callable, Iterator
from re import Match
from typing import TYPE_CHECKING, AnyStr

import pexpect

from .app import App
from .log import MessageQueue, PexpectProcess
from .unity import UNITY_SUMMARY_LINE_REGEX, TestSuite
from .utils import Meta, _InjectMixinCls, remove_asci_color_code, to_bytes, to_list

if TYPE_CHECKING:
    from multiprocessing.synchronize import Event


class Dut(_InjectMixinCls):
    """
    Device under test (DUT) base class

    Attributes:
        pexpect_proc (PexpectProcess): `PexpectProcess` instance
        app (App): `App` instance
        logfile (str): log file path
        test_case_name (str): test case name
    """

    def __init__(
        self,
        pexpect_proc: PexpectProcess,
        msg_queue: MessageQueue,
        app: App,
        pexpect_logfile: str,
        test_case_name: str,
        meta: Meta | None = None,
        _mute_event: 'Event | None' = None,
        **kwargs,
    ) -> None:
        self._q = msg_queue
        self._meta = meta
        self._mute_event = _mute_event

        self.pexpect_proc = pexpect_proc
        self.app = app
        self.logfile = pexpect_logfile
        self.test_case_name = test_case_name

        for k, v in kwargs.items():
            setattr(self, k, v)

        # junit related
        self.testsuite = TestSuite(self.test_case_name)

    @property
    def logdir(self):
        return self._meta.logdir

    def close(self) -> None:
        if self.testsuite.testcases:
            junit_report = os.path.splitext(self.logfile)[0] + '.xml'
            self.testsuite.dump(
                junit_report,
                project_root=self._meta.junit_project_root if self._meta else None,
                build_path=self.app.binary_path,
            )
            logging.info(f'Created unity output junit report: {junit_report}')

    def mute_echo(self) -> None:
        """Suppress stdout echo from the listener process. Log file writing is unaffected."""
        if self._mute_event is not None:
            self._mute_event.set()

    def unmute_echo(self) -> None:
        """Resume stdout echo from the listener process."""
        if self._mute_event is not None:
            self._mute_event.clear()

    @contextlib.contextmanager
    def muted_echo(self) -> Iterator[None]:
        """Context manager that suppresses stdout echo while still logging to file.

        Safe to nest: if echo was already muted before entering, it remains muted on exit.
        """
        was_muted = self._mute_event is not None and self._mute_event.is_set()
        self.mute_echo()
        try:
            yield
        finally:
            if not was_muted:
                self.unmute_echo()

    def capture_payload(
        self,
        start: str,
        end: str,
        start_timeout: float = 10,
        timeout: float = 60,
        mute: bool = False,
    ) -> bytes | None:
        """Capture a delimited payload from the serial output.

        Waits for the exact *start* marker, then reads until the exact *end*
        marker and returns the raw bytes **between** the two markers.

        Stdout echo suppression is best handled automatically by
        registering the markers via the ``mute_patterns`` fixture (see
        :func:`pytest_embedded.plugin.mute_patterns`).  When *mute* is
        ``True`` the event-based manual mute is also engaged as a
        fallback.

        Args:
            start: exact string that marks the beginning of the payload.
            end: exact string that marks the end of the payload.
            start_timeout: seconds to wait for *start* before giving up.
            timeout: seconds to wait for *end* after *start* has been seen.
            mute: additionally engage the manual mute event. (default: False)

        Returns:
            The captured bytes between the markers, or ``None`` if the start
            marker was not seen or the end marker timed out.
        """
        ctx = self.muted_echo() if mute else contextlib.nullcontext()
        with ctx:
            try:
                self.pexpect_proc.expect_exact(start, timeout=start_timeout)
            except (pexpect.EOF, pexpect.TIMEOUT):
                logging.debug('capture_payload: start marker %r not found within %ss', start, start_timeout)
                return None
            except Exception:
                logging.debug('capture_payload: unexpected error waiting for start marker', exc_info=True)
                return None

            try:
                self.pexpect_proc.expect_exact(end, timeout=timeout)
                return self.pexpect_proc.before
            except (pexpect.EOF, pexpect.TIMEOUT):
                logging.warning('capture_payload: end marker %r not found within %ss', end, timeout)
                return None
            except Exception:
                logging.debug('capture_payload: unexpected error waiting for end marker', exc_info=True)
                return None

    def capture_payload_to_file(
        self,
        start: str,
        end: str,
        filepath: str | os.PathLike[str],
        start_timeout: float = 10,
        timeout: float = 60,
        mute: bool = False,
        append: bool = True,
        include_markers: bool = True,
    ) -> bool:
        """Capture a delimited payload and write it to a file.

        This is a convenience wrapper around :meth:`capture_payload` that
        persists the result to *filepath*.

        Args:
            start: exact string that marks the beginning of the payload.
            end: exact string that marks the end of the payload.
            filepath: destination file path (parent directories are created
                automatically).
            start_timeout: seconds to wait for *start* before giving up.
            timeout: seconds to wait for *end* after *start* has been seen.
            mute: additionally engage the manual mute event while capturing.
                (default: False; prefer registering markers via
                ``mute_patterns`` to avoid suppressing output before *start*)
            append: open the file in append mode so that successive calls
                accumulate data (e.g. one call per reboot). (default: True)
            include_markers: wrap the written data with ``start`` / ``end``
                lines so downstream parsers can re-identify each block.
                (default: True)

        Returns:
            ``True`` if the payload was captured and written, ``False``
            otherwise.
        """
        data = self.capture_payload(
            start=start,
            end=end,
            start_timeout=start_timeout,
            timeout=timeout,
            mute=mute,
        )
        if data is None:
            return False

        if isinstance(data, bytes):
            data = data.decode('utf-8', errors='replace')

        try:
            filepath_str = os.fspath(filepath)
            os.makedirs(os.path.dirname(filepath_str) or '.', exist_ok=True)
            mode = 'a' if append else 'w'
            with open(filepath_str, mode, encoding='utf-8') as fh:
                if include_markers:
                    fh.write(start)
                    if not data.startswith(('\n', '\r\n')):
                        fh.write('\n')
                fh.write(data)
                if include_markers:
                    if data and not data.endswith('\n'):
                        fh.write('\n')
                    fh.write(end + '\n')
            logging.info('capture_payload_to_file: payload written to %s', filepath_str)
        except Exception:
            logging.debug('capture_payload_to_file: failed to write %s', filepath, exc_info=True)
            return False

        return True

    def write(self, s: AnyStr) -> None:
        """
        Write to the `MessageQueue` instance
        """
        self._q.put(to_bytes(s))

    def _pexpect_func(func) -> Callable[..., Match | AnyStr]:
        @functools.wraps(func)
        def wrapper(
            self,
            pattern,
            *args,
            expect_all: bool = False,
            not_matching: list[str | re.Pattern] = (),
            return_what_before_match: bool = False,
            **kwargs,
        ) -> Match | AnyStr | list[Match | AnyStr]:
            if return_what_before_match and expect_all:
                raise ValueError('`return_what_before_match` and `expect_all` cannot be `True` at the same time.')

            patterns = to_list(pattern)
            res = []
            while patterns:
                try:
                    index = func(self, pattern, *args, **kwargs)
                except (pexpect.EOF, pexpect.TIMEOUT) as e:
                    debug_str = (
                        f'Not found "{pattern!s}"\n'
                        f'Bytes in current buffer (color code eliminated): {self.pexpect_proc.buffer_debug_str}\n'
                        f'Please check the full log here: {self.logfile}'
                    )
                    raise e.__class__(debug_str) from e

                if self.pexpect_proc.match in [pexpect.EOF, pexpect.TIMEOUT]:
                    res.append(self.pexpect_proc.before.rstrip())
                else:
                    res.append(self.pexpect_proc.match)

                for nm_pattern in to_list(not_matching):
                    if isinstance(nm_pattern, str):
                        nm_pattern = re.compile(nm_pattern.encode())
                    if isinstance(nm_pattern.pattern, str):
                        nm_pattern = re.compile(nm_pattern.pattern.encode())

                    if nm_pattern.search(self.pexpect_proc.before):
                        raise ValueError(f'The pattern {nm_pattern} should not have been matched.')

                if expect_all:
                    patterns.pop(index)
                else:
                    break  # one succeeded. leave the loop

            if return_what_before_match:
                return self.pexpect_proc.before

            if len(res) == 1:
                return res[0]

            return res

        return wrapper

    @_pexpect_func
    def expect(self, pattern, **kwargs) -> Match:
        """
        Expect the `pattern` from the internal buffer. All the arguments will be passed to `pexpect.expect()`.

        Args:
            pattern: string, or compiled regex, or a list of string and compiled regex.

        Keyword Args:
            timeout (float): would raise `pexpect.TIMEOUT` exception when pattern is not matched after timeout
            expect_all (bool): need to match all specified patterns if this flag is `True`.
                Otherwise match any of them could pass
            not_matching: string, or compiled regex, or a list of string and compiled regex.
            return_what_before_match (bool): return the bytes before the matched pattern.
                Cannot be specified together with `expect_all`

        Returns:
            `AnyStr` or `re.Match`

            - `AnyStr`: if you're matching `pexpect.EOF` or `pexpect.TIMEOUT` to get all the current buffers.
            - `re.Match`: if matched given string.
        """
        return self.pexpect_proc.expect(pattern, **kwargs)

    @_pexpect_func
    def expect_exact(self, pattern, **kwargs) -> Match:
        """
        Expect the `pattern` from the internal buffer. All the arguments will be passed to `pexpect.expect_exact()`.

        Args:
            pattern: string, or a list of string

        Keyword Args:
            timeout (float): would raise `pexpect.TIMEOUT` exception when pattern is not matched after timeout
            expect_all (bool): need to match all specified patterns if this flag is `True`.
                Otherwise match any of them could pass
            not_matching: string, or compiled regex, or a list of string and compiled regex.
            return_what_before_match (bool): return the bytes before the matched pattern.
                Cannot be specified together with `expect_all`

        Returns:
            `AnyStr` or `re.Match`

            - `AnyStr`: if you're matching `pexpect.EOF` or `pexpect.TIMEOUT` to get all the current buffers.
            - `re.Match`: if matched given string.
        """
        return self.pexpect_proc.expect_exact(pattern, **kwargs)

    def expect_unity_test_output(
        self,
        remove_asci_escape_code: bool = True,
        timeout: float = 60,
        extra_before: AnyStr | None = None,
    ) -> None:
        """
        Expect a unity test summary block and parse the output into junit report.

        Would combine the junit report into the main one if you use ``pytest --junitxml`` feature.

        Args:
            remove_asci_escape_code: remove asci escape code in the message field. (default: True)
            timeout: timeout. (default: 60 seconds)
            extra_before: would append before the expected bytes.
                Use this argument when need to run `expect` functions between one unity test call.

        Note:
            - Would raise AssertionError at the end of the test if any unity test case result is "FAIL"
            - Would raise TIMEOUT exception at the end of the test \
                if any unity test case execution took longer than timeout value

        Warning:
            - All unity test cases record would be missed if the final report block is uncaught.
        """
        self.expect(UNITY_SUMMARY_LINE_REGEX, timeout=timeout)

        if extra_before:
            log = to_bytes(extra_before) + self.pexpect_proc.before
        else:
            log = self.pexpect_proc.before

        if remove_asci_escape_code:
            log = remove_asci_color_code(log)

        self.testsuite.add_unity_test_cases(
            log,
            additional_attrs={
                'app_path': self.app.app_path,
            },
        )

    @_InjectMixinCls.require_services('idf')
    def run_all_single_board_cases(
        self,
        group: str | None = None,
        reset: bool = False,
        timeout: float = 30,
        run_ignore_cases: bool = False,
    ) -> None:
        """
        Run all multi_stage cases

        Args:
            group: test case group
            reset: whether to perform a hardware reset before running a case
            timeout: timeout. (Default: 30 seconds)
            run_ignore_cases: run ignored test cases or not

        Warning:
            requires enable service ``idf``
        """
        pass
