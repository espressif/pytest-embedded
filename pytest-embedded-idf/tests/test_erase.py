import logging
from unittest.mock import Mock

import esptool.loader
import pytest
from esptool.targets.esp32c2 import ESP32C2ROM
from pytest_embedded_idf import _erase


@pytest.fixture
def rom(monkeypatch):
    esp = object.__new__(ESP32C2ROM)
    esp.check_command = Mock()
    monkeypatch.setattr(_erase, 'time', Mock(monotonic=Mock(side_effect=[0, 5.442, 6, 7])))
    return esp


def test_slow_and_fast_commands(rom, monkeypatch, caplog):
    monkeypatch.setattr(esptool.loader, 'ERASE_REGION_TIMEOUT_PER_MB', 120)
    caplog.set_level(logging.INFO)
    original = rom.check_command
    with _erase.monitor_rom_erase(rom, '/dev/ttyUSB23'):
        assert rom.flash_begin(126992, 65536) == 125
        assert original.call_args.kwargs['timeout'] == pytest.approx(15.23904)
        rom.flash_defl_begin(126992, 10000, 65536)
    assert rom.check_command is original
    assert 'status=slow port=/dev/ttyUSB23 command=FLASH_BEGIN offset=0x10000 bytes=126992' in caplog.text
    assert 'elapsed_s=5.442 timeout_s=15.239 esptool_5_3_1_default_s=3.810' in caplog.text
    assert 'status=ok port=/dev/ttyUSB23 command=FLASH_DEFL_BEGIN' in caplog.text


def test_failure_propagates(rom, caplog):
    original = rom.check_command
    error = TimeoutError()
    original.side_effect = error
    with pytest.raises(TimeoutError) as caught, _erase.monitor_rom_erase(rom, 'port'):
        rom.flash_begin(1024, 0)
    assert caught.value is error
    assert rom.check_command is original
    assert 'status=failed' in caplog.text
    assert 'esptool_5_3_1_default_s=3.000' in caplog.text


def test_bypass(rom, caplog):
    caplog.set_level(logging.INFO)
    original = rom.check_command
    with _erase.monitor_rom_erase(rom, 'port'):
        rom.check_command('other', op=3)
        original.assert_called_once_with('other', op=3)
        rom.flash_begin(0, 0)
    rom.IS_STUB = True
    with _erase.monitor_rom_erase(rom, 'port'):
        assert rom.check_command is original
    assert 'ROM erase' not in caplog.text


@pytest.mark.parametrize('stub', [True, False])
def test_flash_selection(rom, monkeypatch, stub):
    from pytest_embedded_idf.serial import IdfSerial

    original = rom.check_command
    serial = Mock(esp=rom, port='port', erase_nvs=False, _meta=None)
    serial._force_flag.return_value = []
    app = Mock(flash_files=[Mock(encrypted=False, offset=0, file_path='app.bin')])
    app.flash_args = {'extra_esptool_args': {'stub': stub}, 'write_flash_args': []}

    def main(args, esp):
        assert ('--no-stub' in args) is not stub
        assert (esp.check_command is original) is stub

    monkeypatch.setattr(esptool, 'main', main)
    IdfSerial.flash.__wrapped__(serial, app)
    assert rom.check_command is original
