import importlib.util
import io
import os
import shutil
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest
from pytest_embedded_espemu import DEFAULT_IMAGE_FN
from pytest_embedded_espemu.app import EspEmuApp
from pytest_embedded_espemu.espemu import EspEmu
from pytest_embedded_idf.app import FlashFile

espemu_bin_required = pytest.mark.skipif(
    shutil.which('esp-emu') is None,
    reason='Please make sure esp-emu is installed and on PATH. See https://github.com/espressif/esp-emulator#install',
)
xdist_required = pytest.mark.skipif(importlib.util.find_spec('xdist') is None, reason='pytest-xdist is not installed')

_CHIP_HELP = """
      --chip <CHIP>
          Target chip

          [possible values: esp32, esp32c3, esp32s31]
      --console <CONSOLE>
          [possible values: auto, uart0, usb-jtag, usb-cdc]
"""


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
@xdist_required
@pytest.mark.copy_fixture('unit_test_app_idf')
def test_espemu_xdist_merges_firmware_unity_results(testdir):
    testdir.makeconftest(
        """\
import pytest

@pytest.fixture
def espemu_image_path(tmp_path):
    return str(tmp_path / 'flash.bin')
"""
    )
    expected_cases = {'test_first': 'normal_case_pass', 'test_second': 'normal_case_pass_auto_reset'}
    for module, case in expected_cases.items():
        testdir.makepyfile(
            **{
                module: f"""\
def test_on_espemu(dut, worker_id, record_property):
    record_property('worker', worker_id)
    dut.run_single_board_case({case!r}, timeout=10)
"""
            }
        )

    result = testdir.runpytest(
        '-n',
        '2',
        '--dist=loadfile',
        '--max-worker-restart=0',
        '--embedded-services',
        'idf,espemu',
        '--app-path',
        str(testdir.tmpdir / 'unit_test_app_idf'),
        '--build-dir',
        'build_esp32c3',
        '--junitxml=report.xml',
        '--unity-test-report-mode=merge',
    )

    result.assert_outcomes(passed=2)
    suite = ET.parse('report.xml').getroot().find('testsuite')
    assert suite is not None
    assert (suite.get('tests'), suite.get('failures'), suite.get('errors')) == ('2', '0', '0')
    unity_cases = suite.findall('testcase[@is_unity_case="1"]')
    assert sorted((case.get('classname'), case.get('name')) for case in unity_cases) == sorted(expected_cases.items())
    parents = suite.findall('testcase[@is_unity_case="0"]')
    assert sorted((case.get('classname'), case.get('name')) for case in parents) == [
        ('test_first', 'test_on_espemu'),
        ('test_second', 'test_on_espemu'),
    ]
    assert {prop.get('value') for case in parents for prop in case.findall('properties/property[@name="worker"]')} == {
        'gw0',
        'gw1',
    }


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


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_esp32_flash_enc')
def test_pre_flash_enc_espemu_esp32(testdir):
    testdir.makepyfile("""
        def test_pre_flash_enc_espemu_esp32(dut):
            dut.expect('Hello world!', timeout=120)
    """)

    app_path = os.path.join(testdir.tmpdir, 'hello_world_esp32_flash_enc')

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf,espemu',
        '--app-path',
        app_path,
        '--espemu-efuse-path',
        os.path.join(app_path, 'pre_encryption_efuses.bin'),
        '--encrypt',
        'true',
        '--keyfile',
        os.path.join(app_path, 'pre_encryption_key.bin'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.parametrize(('target', 'xts'), [('esp32', False), ('esp32c3', True), ('esp32s3', True)])
def test_encrypted_image_scheme_follows_target(monkeypatch, target, xts):
    calls = []
    monkeypatch.setattr('pytest_embedded_espemu.app.live_print_call', lambda cmd, **_kwargs: calls.append(cmd))
    app = SimpleNamespace(
        target=target,
        keyfile='key.bin',
        encrypted_image_path='encrypted.bin',
        image_path='image.bin',
        _q=io.StringIO(),
    )

    EspEmuApp._write_encrypted_image(app, seek=0x1000)

    (cmd,) = calls
    assert ('--aes-xts' in cmd) is xts
    assert cmd[cmd.index('--address') + 1] == str(0x1000)
    assert cmd[-1] == 'image.bin'


def test_espemu_image_defaults_to_app_binary():
    app = SimpleNamespace(binary_file='/tmp/sketch.ino.merged.bin', image_path=None)

    assert EspEmu._resolve_image_path(None, app) == app.binary_file
    assert EspEmu._resolve_image_path('/tmp/explicit.bin', app) == '/tmp/explicit.bin'
    idf_app = SimpleNamespace(image_path='/tmp/espemu_image.bin')
    assert EspEmu._resolve_image_path(None, idf_app) == '/tmp/espemu_image.bin'
    assert EspEmu._resolve_image_path(None, SimpleNamespace(binary_file='/tmp/sketch.ino.bin')) is None
    assert EspEmu._resolve_image_path(None, SimpleNamespace(binary_file='/tmp/firmware.bin')) is None
    assert EspEmu._resolve_image_path(None, None) is None


def test_parse_supported_targets_from_help():
    chips = EspEmu._parse_supported_targets(_CHIP_HELP)
    assert chips == ('esp32', 'esp32c3', 'esp32s31')
    assert EspEmu._parse_supported_targets('') == ()
    assert EspEmu._parse_supported_targets('[possible values: auto, uart0]') == ()


def test_parse_chips_json():
    assert EspEmu._parse_chips_json('{"chips": ["esp32", "esp32c3"]}') == ('esp32', 'esp32c3')
    assert EspEmu._parse_chips_json('{"socs": ["esp32s3"]}') == ('esp32s3',)
    assert EspEmu._parse_chips_json('["esp32", "esp32h2"]') == ('esp32', 'esp32h2')
    assert EspEmu._parse_chips_json('not json') == ()
    assert EspEmu._parse_chips_json('{"other": ["esp32"]}') == ()
    assert EspEmu._parse_chips_json('{}') == ()


def test_supported_targets_prefers_json(monkeypatch):
    monkeypatch.setattr(EspEmu, '_chips_from_json', classmethod(lambda _cls, _prog_path: ('esp32c6',)))
    monkeypatch.setattr(EspEmu, '_help_text', classmethod(lambda _cls, _prog_path: _CHIP_HELP))
    assert EspEmu.supported_targets() == ('esp32c6',)


def test_unsupported_target_espemu():
    chips = EspEmu._parse_supported_targets(_CHIP_HELP)
    with pytest.raises(ValueError, match='does not support target'):
        EspEmu._require_supported_target('esp32s2', supported=chips)
    for chip in ('esp32c2', 'esp32c61', 'esp32h4', None, ''):
        with pytest.raises(ValueError, match='does not support target'):
            EspEmu._require_supported_target(chip, supported=chips)

    for chip in chips:
        assert EspEmu._require_supported_target(chip, supported=chips) == chip

    # unknown help format: do not reject, clap will
    assert EspEmu._require_supported_target('esp32s2', supported=()) == 'esp32s2'


@espemu_bin_required
def test_supported_targets_come_from_binary():
    chips = EspEmu.supported_targets()
    assert 'esp32' in chips
    assert 'esp32s2' not in chips
    assert EspEmu._require_supported_target('esp32') == 'esp32'
    with pytest.raises(ValueError, match='does not support target'):
        EspEmu._require_supported_target('esp32s2')


def test_flash_args_for_merge_arduino_settings_and_files():
    app = SimpleNamespace(
        flash_settings={'flash-mode': 'dio', 'flash-freq': '80m', 'flash-size': '4MB'},
        flash_files=[
            ('0x1000', '/bootloader.bin'),
            ('0x8000', '/partitions.bin'),
            (0x10000, '/app.bin'),
        ],
    )

    args = EspEmu._flash_args_for_merge(app)

    assert args[:6] == ['--flash-mode', 'dio', '--flash-freq', '80m', '--flash-size', '4MB']
    assert args[6:] == ['0x1000', '/bootloader.bin', '0x8000', '/partitions.bin', '0x10000', '/app.bin']


def test_flash_args_for_merge_idf_write_flash_args_win():
    app = SimpleNamespace(
        write_flash_args=['--flash-mode', 'qio', '0x0', '/bootloader.bin'],
        flash_settings={'flash-mode': 'dio'},
        flash_files=[('0x1000', '/ignored.bin')],
    )

    assert EspEmu._flash_args_for_merge(app) == ['--flash-mode', 'qio', '0x0', '/bootloader.bin']


def test_flash_args_for_merge_flashfile_namedtuple():
    app = SimpleNamespace(
        flash_files=[
            FlashFile(offset=0x1000, file_path='/bootloader.bin'),
            FlashFile(offset=0x8000, file_path='/partitions.bin'),
        ]
    )

    assert EspEmu._flash_args_for_merge(app) == [
        '0x1000',
        '/bootloader.bin',
        '0x8000',
        '/partitions.bin',
    ]


def test_flash_args_for_merge_rejects_empty_app():
    with pytest.raises(ValueError, match='idf or arduino'):
        EspEmu._flash_args_for_merge(None)
    with pytest.raises(ValueError, match='no flash files to merge'):
        EspEmu._flash_args_for_merge(SimpleNamespace(flash_files=[], flash_settings={}))
    with pytest.raises(ValueError, match='no flash files to merge'):
        EspEmu._flash_args_for_merge(
            SimpleNamespace(flash_files=None, flash_settings={'flash-mode': 'dio', 'flash-size': '4MB'})
        )


def test_flash_args_for_merge_prefixed_settings_and_triple():
    app = SimpleNamespace(
        flash_settings={'--flash-mode': 'dio'},
        flash_files=[('0x0', '/bootloader.bin', True)],
    )

    assert EspEmu._flash_args_for_merge(app) == ['--flash-mode', 'dio', '0x0', '/bootloader.bin']


def test_flash_args_for_merge_flashfile_encrypted_ignored():
    app = SimpleNamespace(flash_files=[FlashFile(offset=0x0, file_path='/bootloader.bin', encrypted=True)])

    assert EspEmu._flash_args_for_merge(app) == ['0x0', '/bootloader.bin']


def test_ensure_image_path_uses_existing_file(tmp_path):
    image = tmp_path / 'already.bin'
    image.write_bytes(b'firmware')

    assert EspEmu._ensure_image_path(str(image), None) == str(image)


def test_ensure_image_path_without_app_or_path_raises():
    with pytest.raises(ValueError, match='idf or arduino'):
        EspEmu._ensure_image_path(None, None)


@pytest.mark.copy_fixture('hello_world_arduino')
def test_espemu_merges_arduino_flash_files(testdir):
    from pytest_embedded_arduino import ArduinoApp

    app = ArduinoApp(app_path=os.path.join(testdir.tmpdir, 'hello_world_arduino'))
    dest = os.path.join(app.binary_path, DEFAULT_IMAGE_FN)
    EspEmu._create_merged_image(app, dest)

    assert os.path.isfile(dest)
    assert os.path.getsize(dest) > 0x10000
    with open(dest, 'rb') as f:
        f.seek(0x1000)
        assert f.read(1) == b'\xe9'

    args = EspEmu._flash_args_for_merge(app)
    assert '--flash-mode' in args
    assert '0x1000' in args
    assert app.flash_files[0][1] in args


@pytest.mark.copy_fixture('hello_world_arduino')
def test_ensure_image_path_merges_arduino_when_missing(testdir):
    from pytest_embedded_arduino import ArduinoApp

    app = ArduinoApp(app_path=os.path.join(testdir.tmpdir, 'hello_world_arduino'))
    dest = EspEmu._ensure_image_path(None, app)

    assert dest == os.path.join(app.binary_path, DEFAULT_IMAGE_FN)
    assert os.path.isfile(dest)


@pytest.mark.copy_fixture('hello_world_arduino')
def test_ensure_image_path_prefers_arduino_merged_bin(testdir):
    from pytest_embedded_arduino import ArduinoApp

    app_path = os.path.join(testdir.tmpdir, 'hello_world_arduino')
    app = ArduinoApp(app_path=app_path)
    merged = os.path.join(app.binary_path, app.sketch + '.ino.merged.bin')
    shutil.copy(app.binary_file, merged)

    app = ArduinoApp(app_path=app_path)
    assert app.binary_file == merged
    assert EspEmu._resolve_image_path(None, app) == merged
    assert EspEmu._ensure_image_path(None, app) == merged
    assert not os.path.exists(os.path.join(app.binary_path, DEFAULT_IMAGE_FN))


@pytest.mark.copy_fixture('hello_world_arduino')
def test_arduino_espemu_factory_kwargs(testdir):
    testdir.makepyfile("""
        def test_arduino_espemu_factory_kwargs(_fixture_classes_and_options):
            classes = {cls.__name__ for cls in _fixture_classes_and_options.classes.values()}
            assert classes == {'ArduinoApp', 'EspEmu', 'EspEmuSerial', 'EspEmuDut'}
            assert _fixture_classes_and_options.kwargs['espemu']['espemu_image_path'] is None
            assert _fixture_classes_and_options.kwargs['app']['app_path'].endswith('hello_world_arduino')
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'arduino,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_arduino'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32c3')
def test_idf_espemu_factory_still_uses_espemu_app(testdir):
    testdir.makepyfile("""
        def test_idf_espemu_factory(_fixture_classes_and_options):
            classes = {cls.__name__ for cls in _fixture_classes_and_options.classes.values()}
            assert classes == {'EspEmuApp', 'EspEmu', 'EspEmuSerial', 'EspEmuDut'}
            image_path = _fixture_classes_and_options.kwargs['espemu']['espemu_image_path']
            assert image_path.endswith('espemu_image.bin')
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32c3'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_arduino')
def test_arduino_espemu_explicit_image_path_kwarg(testdir):
    custom = os.path.join(testdir.tmpdir, 'custom.bin')
    testdir.makepyfile("""
        def test_arduino_espemu_explicit_image_path_kwarg(_fixture_classes_and_options):
            assert _fixture_classes_and_options.kwargs['espemu']['espemu_image_path'].endswith('custom.bin')
            classes = {cls.__name__ for cls in _fixture_classes_and_options.classes.values()}
            assert 'ArduinoApp' in classes
            assert 'EspEmuApp' not in classes
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'arduino,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_arduino'),
        '--espemu-image-path',
        custom,
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_arduino')
def test_ensure_image_path_merges_to_explicit_missing_dest(testdir):
    from pytest_embedded_arduino import ArduinoApp

    app = ArduinoApp(app_path=os.path.join(testdir.tmpdir, 'hello_world_arduino'))
    dest = os.path.join(testdir.tmpdir, 'explicit_merged.bin')

    assert EspEmu._ensure_image_path(dest, app) == dest
    assert os.path.isfile(dest)
    assert os.path.getsize(dest) > 0x10000


@pytest.mark.copy_fixture('hello_world_esp32c3')
def test_ensure_image_path_merges_idf_app(testdir):
    from pytest_embedded_idf import IdfApp

    app = IdfApp(app_path=os.path.join(testdir.tmpdir, 'hello_world_esp32c3'))
    dest = EspEmu._ensure_image_path(None, app)

    assert dest == os.path.join(app.binary_path, DEFAULT_IMAGE_FN)
    assert os.path.isfile(dest)
    assert os.path.getsize(dest) > 0x10000


def test_create_merged_image_requires_target(tmp_path):
    app = SimpleNamespace(target=None, flash_files=[('0x0', '/bootloader.bin')])
    with pytest.raises(ValueError, match='idf or arduino'):
        EspEmu._create_merged_image(app, str(tmp_path / 'out.bin'))


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_arduino')
def test_pexpect_by_espemu_arduino(testdir):
    testdir.makepyfile("""
        import pexpect
        import pytest
        from pytest_embedded_arduino import ArduinoApp
        from pytest_embedded_espemu import EspEmu, EspEmuDut, EspEmuSerial

        def test_pexpect_by_espemu_arduino(app, dut, serial):
            assert isinstance(app, ArduinoApp)
            assert app.target == 'esp32'
            assert isinstance(dut, EspEmuDut)
            assert isinstance(serial, EspEmuSerial)
            assert dut.serial is serial
            assert dut.target == 'esp32'
            assert dut.espemu.image_path.endswith('espemu_image.bin')
            dut.expect('Hello Arduino!')
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('Hello Arduino! not found', timeout=1)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'arduino,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_arduino'),
    )

    result.assert_outcomes(passed=1)


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_arduino')
def test_arduino_espemu_hard_reset(testdir):
    testdir.makepyfile("""
        def test_arduino_espemu_hard_reset(dut):
            dut.expect('Hello Arduino!')
            dut.serial.hard_reset()
            dut.expect('Hello Arduino!')
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'arduino,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_arduino'),
    )

    result.assert_outcomes(passed=1)


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_arduino')
def test_arduino_espemu_write(testdir):
    testdir.makepyfile("""
        def test_arduino_espemu_write(dut):
            dut.expect('Hello Arduino!')
            dut.write('ping')
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'arduino,espemu',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_arduino'),
    )

    result.assert_outcomes(passed=1)


@espemu_bin_required
@pytest.mark.copy_fixture('hello_world_arduino')
def test_multi_count_espemu_arduino(testdir):
    testdir.makepyfile("""
        def test_multi_count_espemu_arduino(dut):
            dut[0].expect('Hello Arduino!')
            dut[1].expect('Hello Arduino!')
    """)

    app = os.path.join(testdir.tmpdir, 'hello_world_arduino')
    result = testdir.runpytest(
        '-s',
        '--count',
        2,
        '--embedded-services',
        'arduino,espemu|arduino,espemu',
        '--app-path',
        f'{app}|{app}',
    )

    result.assert_outcomes(passed=1)
