import os
import shutil

import pytest

espemu_bin_required = pytest.mark.skipif(
    shutil.which('esp-emu') is None,
    reason='Please make sure esp-emu is installed and on PATH. See https://github.com/espressif/esp-emulator#install',
)


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_esp32c3')
def test_pexpect_by_espemu(testdir):
    testdir.makepyfile("""
        import pexpect
        import pytest

        def test_pexpect_by_espemu(dut):
            dut.expect('Hello world!')
            dut.expect('Restarting')
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('foo bar not found', timeout=1)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32c3'),
    )

    result.assert_outcomes(passed=1)


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_esp32c3')
def test_espemu_write_efuse(testdir):
    efuse_path = os.path.join(testdir.tmpdir, 'efuse.bin')

    testdir.makepyfile(f"""
        def test_espemu_write_efuse(dut):
            dut.espemu.execute_efuse_command('burn-custom-mac 00:11:22:33:44:55')

            with open({efuse_path!r}, 'rb') as f:
                content = f.read()

            # the emulator writes the eFuse image back when it exits, so the
            # burned MAC is there for the next run
            assert len(content) == 336
            assert bytes.fromhex('001122334455') in content
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32c3'),
        '--espemu-efuse-path',
        efuse_path,
    )

    result.assert_outcomes(passed=1)


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_esp32c3')
def test_multi_count_espemu(testdir):
    testdir.makepyfile("""
        def test_multi_count_espemu(dut):
            dut[0].expect('Hello world!')
            dut[1].expect('Restarting')
    """)

    result = testdir.runpytest(
        '-s',
        '--count',
        2,
        '--embedded-services',
        'idf,espemu|idf,espemu',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32c3")}|{os.path.join(testdir.tmpdir, "hello_world_esp32c3")}',
    )

    result.assert_outcomes(passed=1)


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_esp32')
def test_unsupported_target_espemu(testdir):
    testdir.makepyfile("""
        def test_unsupported_target_espemu(dut):
            pass
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32'),  # esp32, not emulated
    )

    result.assert_outcomes(errors=1)


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_esp32c3')
def test_serial_is_the_fixture(testdir):
    testdir.makepyfile("""
        from pytest_embedded_espemu import EspEmuSerial

        def test_serial_is_the_fixture(dut, serial):
            assert isinstance(serial, EspEmuSerial)
            assert dut.serial is serial

            # the serial is built from the port alone, the one the emulator serves
            assert serial.control_port is not None
            assert serial.control_port == dut.espemu.control_port

            # and that is enough to drive it: the reset is answered, not refused
            serial.hard_reset()
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32c3'),
    )

    result.assert_outcomes(passed=1)
