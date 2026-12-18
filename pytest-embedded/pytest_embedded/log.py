import errno
import logging
import multiprocessing
import os
import subprocess
import tempfile
import textwrap
import uuid
from multiprocessing import queues
from multiprocessing.managers import BaseManager
from typing import AnyStr

import pexpect.fdpexpect
from pexpect import EOF, TIMEOUT
from pexpect.utils import poll_ignore_interrupts, select_ignore_interrupts

from .utils import Meta, remove_asci_color_code, to_bytes, to_str, utcnow_str

_ctx = multiprocessing.get_context('spawn')


class MessageQueueManager(BaseManager):
    pass


class MessageQueue(queues.Queue):
    def __init__(self, *args, **kwargs):
        if 'ctx' not in kwargs:
            kwargs['ctx'] = _ctx

        super().__init__(*args, **kwargs)

    def put(self, obj, **kwargs):
        if not isinstance(obj, str | bytes):
            super().put(obj, **kwargs)
            return

        if obj == '' or obj == b'':
            return

        _b = to_bytes(obj)
        try:
            super().put(_b, **kwargs)
        except Exception:  # queue might be closed
            pass

    def write(self, s: AnyStr):
        self.put(s)

    def flush(self):
        pass

    def isatty(self):
        return True


MessageQueueManager.register('MessageQueue', MessageQueue)


class PexpectProcess(pexpect.fdpexpect.fdspawn):
    """
    Use a temp file to gather multiple inputs into one output, and do `pexpect.expect()` from one place.
    """

    @property
    def buffer_debug_str(self):
        return textwrap.shorten(
            remove_asci_color_code(to_str(self.buffer)),
            width=200,
            placeholder=f'... (total {len(self.buffer)} bytes)',
        )

    def read_nonblocking(self, size: int = 1, timeout: int = -1) -> bytes:
        """
        Since we're using real file stream, here we only raise an EOF error when the file stream has been closed.
        This could solve the `os.read()` blocked issue.

        Args:
            size: Read at most *size* bytes.
            timeout: Wait timeout seconds for file descriptor to be
                ready to read. When -1 (default), use `self.timeout`. When 0, poll.

        Returns:
            String containing the bytes read
        """
        try:
            if os.name == 'posix':
                if timeout == -1:
                    timeout = self.timeout
                rlist = [self.child_fd]
                wlist = []
                xlist = []
                if self.use_poll:
                    rlist = poll_ignore_interrupts(rlist, timeout)
                else:
                    rlist, wlist, xlist = select_ignore_interrupts(rlist, wlist, xlist, timeout)
                if self.child_fd not in rlist:
                    raise TIMEOUT('Timeout exceeded.')

            s = os.read(self.child_fd, size)
        except OSError as err:
            if err.args[0] == errno.EIO:  # Linux-style EOF
                pass
            if err.args[0] == errno.EBADF:  # Bad file descriptor
                raise EOF('Bad File Descriptor')
            raise
        except ValueError as err:
            if err.args[0] == 'file descriptor cannot be a negative integer (-1)':
                raise EOF('Bad File Descriptor')
            raise

        s = self._decoder.decode(s, final=False)
        self._log(s, 'read')
        return s

    def terminate(self, force=False):  # noqa
        """
        Close the temporary file stream and itself.
        """
        self.close()


def live_print_call(*args, msg_queue: MessageQueue | None = None, expect_returncode: int = 0, **kwargs):
    """
    Run a subprocess and forward its output to the DUT queue or logger.

    Args:
        msg_queue: `MessageQueue` instance. When omitted, output is logged at DEBUG, or ERROR on failure.
        expect_returncode: expect return code. (Default 0). Would raise exception when return code is different

    Note:
        This function behaves the same as `subprocess.call()`, it would block your current process.
    """
    default_kwargs = {
        'stdout': subprocess.PIPE,
        'stderr': subprocess.STDOUT,
    }
    default_kwargs.update(kwargs)

    with subprocess.Popen(*args, **default_kwargs) as process:
        output, _ = process.communicate()
        if output:
            if msg_queue is not None:
                msg_queue.put(output)
            else:
                level = logging.DEBUG if process.returncode == expect_returncode else logging.ERROR
                logging.log(level, '%s', to_str(output).rstrip())

    if process.returncode != expect_returncode:
        raise subprocess.CalledProcessError(process.returncode, process.args)


class _PopenRedirectProcess(_ctx.Process):
    def __init__(self, msg_queue: MessageQueue, logfile: str):
        super().__init__(target=self._forward_io, args=(msg_queue, logfile), daemon=True)

    @staticmethod
    def _forward_io(msg_queue, logfile) -> None:
        # Binary, because the file is still being written to: a text-mode read finalizes the
        # decoder at every temporary EOF, and a UTF-8 sequence straddling that boundary raises
        # UnicodeDecodeError. `except Exception` below would swallow it and this process would
        # exit 0, cutting the output off for the rest of the session. Decoding here is not
        # needed either - `MessageQueue.put` re-encodes with `to_bytes`, the pexpect buffer is
        # bytes, and the serial transport already forwards `read_all()` undecoded.
        with open(logfile, 'rb') as fr:
            while True:
                try:
                    msg_queue.put(fr.read())  # msg_queue may be closed
                except Exception:
                    break


class DuplicateStdoutPopen(subprocess.Popen):
    """
    Subclass of `subprocess.Popen` that redirect the output into the `MessageQueue` instance
    """

    SOURCE = 'POPEN'
    REDIRECT_CLS = _PopenRedirectProcess

    def __init__(self, msg_queue: MessageQueue, cmd: str | list[str] = [], meta: Meta | None = None, **kwargs):
        self._q = msg_queue
        self._p = None

        if meta:
            logdir = meta.logdir
            logfile_extension = meta.logfile_extension
        else:
            logdir = os.path.join(
                tempfile.gettempdir(),
                utcnow_str(),
            )
            os.makedirs(logdir, exist_ok=True)
            logfile_extension = '.log'

        # we use real log file to record output, pipe-like file object won't be non-blocking.
        _log_file = os.path.join(logdir, f'{self.SOURCE.lower()}-{uuid.uuid4()}{logfile_extension}')
        self._fw = open(_log_file, 'w')
        self._logfile = _log_file
        self._logfile_offset = 0
        logging.debug(f'temp log file: {_log_file}')

        self._cmd = cmd

        # Only start subprocess if command is not empty
        if cmd and cmd != []:
            kwargs.update(
                {
                    'bufsize': 0,
                    'stdin': subprocess.PIPE,
                    'stdout': self._fw,
                    'stderr': self._fw,
                }
            )

            logging.debug('Executing %s', ' '.join(cmd) if isinstance(cmd, list) else cmd)
            super().__init__(cmd, **kwargs)
        else:
            # For empty commands, initialize minimal subprocess.Popen attributes
            logging.debug('Empty command provided, not starting subprocess')
            self.args = cmd
            self.returncode = None
            self.pid = None
            self.stdin = None
            self.stdout = None
            self.stderr = None

        # some sub classes does not need to redirect to the message queue, they use blocking-IO instead and
        # return the response immediately in `write()`
        if self.REDIRECT_CLS:
            self._p = self.REDIRECT_CLS(msg_queue, _log_file)
            self._p.start()

    def close(self):
        if self._p:
            self._p.terminate()

        self._fw.close()

    def terminate(self):
        self.close()

        super().terminate()

    def write(self, s: AnyStr) -> None:
        r"""
        Write to `stdin` via `stdin.write`.

        - If the input is `str`, will encode to `bytes` and add a b'\\n' automatically in the end.
        - If the input is `bytes`, will pass this directly.

        Args:
            s: bytes or str
        """
        logging.debug(f'{self.SOURCE} ->: {to_str(s)}')
        self.stdin.write(to_bytes(s, '\n'))
