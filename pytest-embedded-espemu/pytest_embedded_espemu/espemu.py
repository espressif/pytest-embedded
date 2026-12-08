import contextlib
import functools
import json
import logging
import os
import re
import shlex
import socket
import subprocess
import sys
import time
import typing as t

from pytest_embedded.log import DuplicateStdoutPopen, live_print_call

from . import DEFAULT_IMAGE_FN

if t.TYPE_CHECKING:
    from pytest_embedded.app import App


def send_control_command(port: int | None, command: str, timeout: float = 30) -> str:
    """Send one command to an esp-emu control channel and return its reply."""
    if port is None:
        raise NotImplementedError(
            'this esp-emu build has no --control-tcp channel; a newer emulator is needed for device-state operations'
        )
    # The emulator binds the channel while it is starting, so a test whose
    # first action is a device-state operation can arrive before it is
    # listening. Retry until the deadline rather than fail the case.
    deadline = time.time() + timeout
    while True:
        try:
            sock = socket.create_connection(('127.0.0.1', port), timeout=timeout)
            break
        except ConnectionRefusedError:
            if time.time() >= deadline:
                raise
            time.sleep(0.1)
    with sock:
        sock.sendall(f'{command}\n'.encode())
        with sock.makefile('rb') as reader:
            reply = reader.readline().decode().strip()
    if reply.startswith('err:'):
        raise RuntimeError(f'esp-emu rejected {command!r}: {reply}')
    return reply


class EspEmu(DuplicateStdoutPopen):
    """
    esp-emu class (https://github.com/espressif/esp-emulator)

    The emulator runs with UART0 attached to stdio: its output streams
    straight into the pexpect process and `write()` feeds the firmware's
    UART RX via stdin. No sockets are involved.
    """

    SOURCE = 'ESPEMU'

    ESPEMU_PROG_PATH = 'esp-emu'

    _POSSIBLE_VALUES_RE = re.compile(r'\[possible values:\s*([^\]]+)\]', re.DOTALL)

    # esp-emu reads and writes a QEMU compatible eFuse image of this size. A
    # blank one means "nothing burned", which is the state a test starts from
    # unless it is given an image of its own.
    EFUSE_IMAGE_SIZE = 336

    # Boot to the ROM loader instead of the firmware, so esptool and espefuse
    # can drive the emulator over the UART socket. There are no modem control
    # lines on a socket, so the strap has to be set at launch.
    DOWNLOAD_MODE_STRAP = '0x02'

    def __init__(
        self,
        espemu_image_path: str | None = None,
        espemu_prog_path: str | None = None,
        espemu_cli_args: str | None = None,
        espemu_extra_args: str | None = None,
        espemu_efuse_path: str | None = None,
        espemu_control_port: int | None = None,
        app: t.Optional['App'] = None,
        **kwargs,
    ):
        """
        Args:
            espemu_image_path: image path (merged flash binary)
            espemu_prog_path: esp-emu program path
            espemu_cli_args: esp-emu CLI arguments
            espemu_extra_args: esp-emu CLI extra arguments, will be appended to `espemu_cli_args`
            espemu_efuse_path: eFuse image the emulator reads at start and writes back on exit
            espemu_control_port: port to serve the control channel on, from `pick_control_port`;
                `None` runs without one
            app: `EspEmuApp` or `ArduinoApp` instance, used to detect the target chip
        """
        self.app = app

        espemu_prog_path = espemu_prog_path or self.ESPEMU_PROG_PATH
        image_path = self._ensure_image_path(espemu_image_path, app, kwargs.get('msg_queue'))
        target = self._require_supported_target(getattr(self.app, 'target', None), prog_path=espemu_prog_path)

        self.espemu_prog_path = espemu_prog_path
        self.image_path = image_path
        self.target = target
        self.efuse_path = espemu_efuse_path

        efuse_args = []
        if self.efuse_path:
            self._create_efuse_image(self.efuse_path)
            logging.debug('The eFuse image will be saved to: %s', self.efuse_path)
            efuse_args = ['--efuse', self.efuse_path]
        self.control_port = espemu_control_port
        control_args = []
        if self.control_port is not None:
            control_args = ['--control-tcp', f'127.0.0.1:{self.control_port}']

        cmd = [
            espemu_prog_path,
            '--chip',
            target,
            '--firmware',
            image_path,
            *efuse_args,
            *control_args,
            *shlex.split(espemu_cli_args or ''),
            *shlex.split(espemu_extra_args or ''),
        ]

        super().__init__(cmd=cmd, **kwargs)

    @classmethod
    def supported_targets(cls, prog_path: str | None = None) -> tuple[str, ...]:
        """Chips this ``esp-emu`` build accepts as ``--chip``.

        Prefer ``esp-emu chips`` JSON. Fall back to clap ``--help`` on older
        binaries that have no such subcommand.
        """
        prog = prog_path or cls.ESPEMU_PROG_PATH
        return cls._chips_from_json(prog) or cls._parse_supported_targets(cls._help_text(prog))

    @classmethod
    @functools.lru_cache(maxsize=16)
    def _chips_from_json(cls, prog_path: str) -> tuple[str, ...]:
        """``esp-emu chips`` stdout, or empty if this build has no such command."""
        try:
            out = subprocess.run([prog_path, 'chips'], capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return ()
        if out.returncode != 0:
            return ()
        return cls._parse_chips_json(out.stdout)

    @staticmethod
    def _parse_chips_json(text: str) -> tuple[str, ...]:
        """``{"chips": [...]}`` / ``{"socs": [...]}`` / a JSON array of names."""
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return ()
        if isinstance(data, dict):
            raw = data.get('chips', data.get('socs'))
        else:
            raw = data
        if not isinstance(raw, list):
            return ()
        chips = tuple(str(item) for item in raw if item)
        return chips

    @classmethod
    def _parse_supported_targets(cls, help_text: str) -> tuple[str, ...]:
        """Read ``--chip`` values out of clap help. Empty if the text has none."""
        for match in cls._POSSIBLE_VALUES_RE.finditer(help_text):
            chips = tuple(part.strip() for part in match.group(1).replace('\n', ' ').split(',') if part.strip())
            # ``--chip`` is the enum that includes the original ESP32; later
            # clap lists (console, wifi, and others) do not.
            if 'esp32' in chips:
                return chips
        return ()

    @classmethod
    def _require_supported_target(
        cls,
        target: str | None,
        *,
        prog_path: str | None = None,
        supported: t.Sequence[str] | None = None,
    ) -> str:
        chips = tuple(supported) if supported is not None else cls.supported_targets(prog_path)
        if chips and target not in chips:
            raise ValueError(f'esp-emu does not support target {target!r}. Supported targets: {", ".join(chips)}')
        if not target:
            raise ValueError(
                f'esp-emu does not support target {target!r}.'
                + (f' Supported targets: {", ".join(chips)}' if chips else '')
            )
        return target

    @staticmethod
    def _resolve_image_path(espemu_image_path: str | None, app: t.Optional['App']) -> str | None:
        """Pick a merged flash image the same way QEMU does.

        An explicit ``--espemu-image-path`` wins. Otherwise use the image
        ``EspEmuApp`` already merged, or an Arduino ``.ino.merged.bin``.
        """
        if espemu_image_path:
            return espemu_image_path
        image_path = getattr(app, 'image_path', None)
        if image_path:
            return image_path
        binary_file = getattr(app, 'binary_file', None)
        if binary_file and os.path.basename(binary_file).endswith('.merged.bin'):
            return binary_file
        return None

    @classmethod
    def _ensure_image_path(
        cls,
        espemu_image_path: str | None,
        app: t.Optional['App'],
        msg_queue: t.Any = None,
    ) -> str:
        image_path = cls._resolve_image_path(espemu_image_path, app)
        if image_path and os.path.exists(image_path):
            return image_path

        dest = image_path
        if not dest and app and getattr(app, 'binary_path', None):
            dest = os.path.join(app.binary_path, DEFAULT_IMAGE_FN)
        if not dest:
            raise ValueError(
                'Please specify --espemu-image-path or use the espemu service together with idf or arduino'
            )
        return cls._create_merged_image(app, dest, msg_queue)

    @staticmethod
    def _flash_args_for_merge(app: t.Optional['App']) -> list[str]:
        """esptool merge-bin arguments from an IDF or Arduino app."""
        if app is None:
            raise ValueError(
                'Please specify --espemu-image-path or use the espemu service together with idf or arduino'
            )

        write_flash_args = getattr(app, 'write_flash_args', None)
        if write_flash_args:
            return list(write_flash_args)

        args: list[str] = []
        for key, value in (getattr(app, 'flash_settings', None) or {}).items():
            flag = key if str(key).startswith('--') else f'--{key}'
            args.extend([flag, str(value)])

        file_args: list[str] = []
        for item in getattr(app, 'flash_files', None) or []:
            if hasattr(item, 'offset') and hasattr(item, 'file_path'):
                file_args.extend([hex(item.offset), item.file_path])
            elif isinstance(item, tuple | list) and len(item) >= 2:
                addr, path = item[0], item[1]
                file_args.extend([addr if isinstance(addr, str) else hex(int(addr)), path])

        if not file_args:
            raise ValueError('Cannot create an esp-emu image: the app has no flash files to merge')
        return args + file_args

    @classmethod
    def _create_merged_image(cls, app: t.Optional['App'], image_path: str, msg_queue: t.Any = None) -> str:
        """Merge bootloader, partition table and app into one flash image."""
        try:
            import esptool  # noqa: F401
        except ImportError:
            raise ImportError(
                'esptool is required for creating esp-emu images. '
                'Please install esptool with "pip install -U esptool" or use an existing image.'
            )

        target = getattr(app, 'target', None)
        if not target:
            raise ValueError(
                'Please specify --espemu-image-path or use the espemu service together with idf or arduino'
            )

        cmd = [
            sys.executable,
            '-m',
            'esptool',
            '--chip',
            target,
            'merge-bin',
            '-o',
            image_path,
            *cls._flash_args_for_merge(app),
        ]
        cwd = getattr(app, 'binary_path', None) or os.getcwd()
        if msg_queue is not None:
            with contextlib.redirect_stdout(msg_queue):
                live_print_call(cmd, cwd=cwd)
        else:
            live_print_call(cmd, cwd=cwd)
        return image_path

    @classmethod
    def _create_efuse_image(cls, path: str) -> None:
        """Create a blank eFuse image, keeping one that already exists."""
        if os.path.exists(path):
            return

        with open(path, 'wb') as f:
            f.write(b'\x00' * cls.EFUSE_IMAGE_SIZE)

    def execute_efuse_command(self, command: str) -> None:
        """
        Run an espefuse command against the emulator.

        A second emulator instance is started in download mode with its UART on
        a socket, since the running one is booted into the firmware and a socket
        carries no reset lines. The instance writes the eFuse image back on
        exit, and the running emulator then reads it back over the control
        channel, which resets it -- so the burn takes effect on the machine
        under test as well as on the next start.

        Args:
            command: espefuse command line, e.g. "burn-custom-mac 00:11:22:33:44:55"
        """
        import espefuse

        if not self.efuse_path:
            raise ValueError('No eFuse image set. Please use --espemu-efuse-path')

        available_port = self._free_port()

        child = subprocess.Popen(
            [
                self.espemu_prog_path,
                '--chip',
                self.target,
                '--firmware',
                self.image_path,
                '--efuse',
                self.efuse_path,
                '--strap-mode',
                self.DOWNLOAD_MODE_STRAP,
                '--uart-tcp',
                f'127.0.0.1:{available_port}',
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            self._wait_for_port(available_port)
            args = [arg for arg in shlex.split(command) if arg != '--do-not-confirm']
            # espefuse registers a click result callback on its module-level
            # group every time it is invoked, chaining onto the one already
            # there. A suite that burns in a loop -- ESP-IDF's secure boot does
            # so 1150 times -- overflows the stack somewhere past 950 calls.
            # The callback only acts when one invocation carries several burn
            # commands, which is never the case here.
            espefuse.cli._result_callback = None
            espefuse.main(
                [
                    '--port',
                    f'socket://127.0.0.1:{available_port}',
                    '--chip',
                    self.target,
                    '--do-not-confirm',
                    *args,
                ]
            )
        finally:
            child.terminate()
            child.wait(timeout=10)

        # The child wrote the burned image out as it exited, but this emulator
        # still holds the eFuses it read at start, so a later reset would not
        # see the burn. Read the new image into the running machine, which
        # resets it -- the same thing a burn needs on hardware to take effect.
        # A build without the command keeps the older behaviour: the burn is in
        # the image for the next start, just not in the machine already up.
        if self.control_port is not None and self.supports_efuse_load:
            self.control_command(f'efuse-load {self.efuse_path}')

    @staticmethod
    def _wait_for_port(port: int, timeout: float = 30) -> None:
        """Wait until the emulator accepts connections on its UART socket."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.5)
                if s.connect_ex(('127.0.0.1', port)) == 0:
                    return
            time.sleep(0.1)

        raise TimeoutError(f'esp-emu did not open its UART socket on port {port} within {timeout}s')

    @staticmethod
    def _free_port() -> int:
        """An unused local port for one of the emulator's sockets."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', 0))
            return int(s.getsockname()[1])

    @classmethod
    def pick_control_port(cls, prog_path: str | None = None) -> int | None:
        """
        A free port for the control channel, or `None` if this build has none.

        A chip reset has no in-band form — on hardware it is a DTR/RTS toggle
        into EN, and pyserial's `socket://` handler ignores modem control
        lines — so it goes over esp-emu's control channel. Older binaries do
        not have the flag, and passing an unknown one makes them exit, so ask
        first. Chosen before either the emulator or its serial exists, so both
        can be handed the same port.
        """
        if '--control-tcp' not in cls._help_text(prog_path or cls.ESPEMU_PROG_PATH):
            return None
        return cls._free_port()

    @functools.cached_property
    def supports_efuse_load(self) -> bool:
        """Whether this build takes `efuse-load`, which arrived after the channel did."""
        return 'efuse-load' in self._help_text(self.espemu_prog_path)

    @classmethod
    @functools.lru_cache(maxsize=16)
    def _help_text(cls, prog_path: str) -> str:
        """This esp-emu build's help, which is what says which flags,
        ``--chip`` values, and control-channel commands it has. Empty if it
        cannot be run."""
        try:
            out = subprocess.run([prog_path, '--help'], capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return ''
        return out.stdout + out.stderr

    def control_command(self, command: str, timeout: float = 30) -> str:
        """Send one command to this emulator's control channel and return its reply."""
        return send_control_command(self.control_port, command, timeout)

    def _hard_reset(self):
        """
        Reset the emulated chip, the way a DTR/RTS toggle does on hardware.

        The emulator process keeps running, so the dut's output stream, its
        expect history and the log all continue across the reset.
        """
        self.control_command('reset')
