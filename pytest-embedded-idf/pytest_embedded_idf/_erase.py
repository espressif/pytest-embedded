import logging
import struct
import time
from contextlib import contextmanager


@contextmanager
def monitor_rom_erase(esp, port):
    """Time ROM erase requests without changing the loader's timeout or output."""
    if esp.IS_STUB:
        yield
        return

    original = esp.check_command
    inherited = 'check_command' not in vars(esp)
    commands = {0x02: 'FLASH_BEGIN', 0x10: 'FLASH_DEFL_BEGIN'}

    def checked(*args, **kwargs):
        op = args[1] if len(args) > 1 else kwargs.get('op')
        data = args[2] if len(args) > 2 else kwargs.get('data', b'')
        timeout = kwargs.get('timeout')
        if op not in commands or len(data) < 16 or timeout is None:
            return original(*args, **kwargs)

        size, _, _, offset = struct.unpack_from('<IIII', data)
        if not size:
            return original(*args, **kwargs)

        # Fixed reference for comparing runs even when the configured deadline changes.
        reference = max(3.0, 30 * size / 1_000_000)
        start = time.monotonic()
        status = 'failed'
        try:
            result = original(*args, **kwargs)
            status = 'ok'
            return result
        finally:
            elapsed = time.monotonic() - start
            if status == 'ok' and elapsed > reference:
                status = 'slow'
            logging.log(
                logging.INFO if status == 'ok' else logging.WARNING,
                'ROM erase status=%s port=%s command=%s offset=%#x bytes=%d elapsed_s=%.3f '
                'timeout_s=%.3f esptool_5_3_1_default_s=%.3f',
                status,
                port,
                commands[op],
                offset,
                size,
                elapsed,
                timeout,
                reference,
            )

    esp.check_command = checked
    try:
        yield
    finally:
        if inherited:
            del esp.check_command
        else:
            esp.check_command = original
