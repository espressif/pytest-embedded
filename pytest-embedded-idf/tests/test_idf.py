import os
import platform
import re
import tempfile
import xml.etree.ElementTree as ET

import pytest
from pytest_embedded_idf.dut import IdfDut

toolchain_required = pytest.mark.skipif(
    os.getenv('PATH') is None or os.path.join('riscv32-esp-elf-gdb', 'bin') not in os.getenv('PATH'),
    reason="'riscv32-esp-elf-gdb' is not found in $PATH. The test execution will be skipped",
)


@pytest.mark.copy_fixture('hello_world_esp32')
def test_idf_serial_flash(testdir):
    testdir.makepyfile("""
        import pexpect
        import pytest

        def test_idf_serial_flash(dut):
            dut.expect('Hash of data verified.')  # from flash
            dut.expect('Hello world!')
            dut.expect('Restarting')
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('foo bar not found', timeout=1)
            assert dut.serial.esp_flash_force == False
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32')
def test_esp_flash_force_flag(testdir):
    testdir.makepyfile("""
        import pexpect
        import pytest

        def test_idf_serial_flash(dut):
            dut.expect('Hello world!')
            assert dut.serial.esp_flash_force == True
    """)
    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32'),
        '--esp-flash-force',
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32', 'hello_world_esp32c3', 'unit_test_app_idf')
def test_custom_idf_device_dut(testdir):
    p = os.path.join(testdir.tmpdir, 'hello_world_esp32')
    p_c3 = os.path.join(testdir.tmpdir, 'hello_world_esp32c3')

    unity_test_app_path = os.path.join(testdir.tmpdir, 'unit_test_app_idf')

    testdir.makepyfile(f"""
        import pytest

        def test_idf_custom_dev():
            from pytest_embedded.dut_factory import DutFactory
            dut = DutFactory.create(embedded_services='esp,idf', app_path=r'{p}')
            dut.expect("Hello")

        def test_idf_mixed(dut):
            from pytest_embedded.dut_factory import DutFactory
            dut_c3 = DutFactory.create(embedded_services='esp,idf', app_path=r'{p_c3}')
            dut_c3.expect("Hello")
            dut.expect("Hello")
            assert dut_c3.serial.port!=dut.serial.port

        def test_idf_unity_tester():
            from pytest_embedded.dut_factory import DutFactory
            dut1 = DutFactory.create(
                embedded_services='esp,idf', app_path=r'{unity_test_app_path}', build_dir='build_esp32'
            )
            dut2 = DutFactory.create(
                embedded_services='esp,idf', app_path=r'{unity_test_app_path}', build_dir='build_esp32c3'
            )
            tester = DutFactory.unity_tester(dut1, dut2)
            tester.run_all_multi_dev_cases(timeout=10)

        def test_idf_run_all_single_board_cases():
            from pytest_embedded.dut_factory import DutFactory
            dut1 = DutFactory.create(
                embedded_services='esp,idf', app_path=r'{unity_test_app_path}', build_dir='build_esp32'
            )
            dut1.run_all_single_board_cases(reset=True, timeout=10)
    """)

    result = testdir.runpytest(
        '-s',
        '--app-path',
        p,
        '--embedded-services',
        'esp,idf',
        '--junitxml',
        'report.xml',
    )
    result.assert_outcomes(passed=3, failed=1)

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '2'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '6'


@pytest.mark.copy_fixture('hello_world_esp32', 'gen_esp32part.py')
def test_idf_serial_flash_with_erase_nvs(testdir):
    testdir.makepyfile("""
        import pexpect
        import pytest

        def test_idf_serial_flash_with_erase_nvs(dut):
            dut.expect('region')  # from "erase-nvs"
            dut.expect('Hash of data verified.')  # from flash
            dut.expect('Hello world!')
            dut.expect('Restarting')
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('foo bar not found', timeout=1)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32'),
        '--part-tool',
        os.path.join(testdir.tmpdir, 'gen_esp32part.py'),
        '--erase-nvs',
        'y',
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32')
def test_idf_serial_flash_with_erase_nvs_but_no_parttool(testdir, capsys, monkeypatch):
    monkeypatch.setenv('IDF_PATH', tempfile.tempdir)

    testdir.makepyfile("""
        import pexpect
        import pytest

        def test_idf_serial_flash(dut):
            dut.expect('Hash of data verified.')  # from flash
            dut.expect('Hello world!')
            dut.expect('Restarting')
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('foo bar not found', timeout=1)
    """)
    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32'),
        '--erase-nvs',
        'y',
    )

    result.assert_outcomes(errors=1)
    assert 'Partition Tool not found' in capsys.readouterr().out


@pytest.mark.copy_fixture('hello_world_esp32c3')
def test_idf_app(testdir):
    testdir.makepyfile("""
        import pytest

        def test_idf_app(app, dut):
            assert len(app.flash_files) == 3
            assert app.target == 'esp32c3'

            with pytest.raises(AttributeError):
                assert getattr(dut, 'serial')
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32c3'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32', 'hello_world_esp32c3')
def test_multi_dut_app(testdir):
    testdir.makepyfile("""
        import pytest

        def test_multi_dut_app(app, dut):
            assert len(app[0].flash_files) == 3
            assert app[0].target == 'esp32'

            assert len(app[1].flash_files) == 3
            assert app[1].target == 'esp32c3'

            assert getattr(dut[0], 'serial')
            with pytest.raises(AttributeError):
                assert getattr(dut[1], 'serial')
    """)

    result = testdir.runpytest(
        '-s',
        '--count',
        2,
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}|{os.path.join(testdir.tmpdir, "hello_world_esp32c3")}',
        '--embedded-services',
        'esp,idf|idf',
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32', 'hello_world_esp32c3', 'gen_esp32part.py')
def test_multi_dut_autoflash(testdir):
    testdir.makepyfile("""
        import pytest
        import pexpect

        def test_multi_dut_autoflash(app, dut):
            skip_dut = dut[0]
            auto_dut = dut[1]
            with pytest.raises(pexpect.TIMEOUT):
                skip_dut.expect('Hash of data verified.', timeout=5)
            auto_dut.expect('Hash of data verified.', timeout=5)
    """)

    result = testdir.runpytest(
        '-s',
        '--count',
        2,
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}|{os.path.join(testdir.tmpdir, "hello_world_esp32c3")}',
        '--skip-autoflash',
        'y|false',
        '--embedded-services',
        'esp,idf',
        '--part-tool',
        os.path.join(testdir.tmpdir, 'gen_esp32part.py'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32', 'gen_esp32part.py')
def test_cache_skip_autoflash(testdir, caplog, first_index_of_messages):
    testdir.makepyfile("""
        import pytest
        import pexpect

        def test_autoflash(app, dut):
            dut.expect('Hash of data verified.', timeout=5)

        def test_autoflash_again(app, dut):
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('Hash of data verified.', timeout=5)
    """)

    result = testdir.runpytest(
        '-s',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}',
        '--embedded-services',
        'esp,idf',
        '--part-tool',
        os.path.join(testdir.tmpdir, 'gen_esp32part.py'),
        '--log-cli-level',
        'DEBUG',
    )

    result.assert_outcomes(passed=2)

    set_app_cache_i = first_index_of_messages(
        re.compile(r'^set port-app cache:.+hello_world_esp32[\\/]build$', re.MULTILINE),
        caplog.messages,
    )
    first_index_of_messages(
        re.compile(r'^hit port-app cache:.+hello_world_esp32[\\/]build$', re.MULTILINE),
        caplog.messages,
        set_app_cache_i + 1,
    )


@pytest.mark.copy_fixture('hello_world_esp32', 'gen_esp32part.py')
def test_cache_skip_autoflash_with_confirm(testdir, caplog, first_index_of_messages):
    testdir.makepyfile("""
        import pytest
        import pexpect

        def test_autoflash(app, dut):
            dut.expect('Hash of data verified.', timeout=5)

        def test_autoflash_again(app, dut):
            with pytest.raises(pexpect.TIMEOUT):
                dut.expect('Hash of data verified.', timeout=5)
    """)

    result = testdir.runpytest(
        '-s',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}',
        '--embedded-services',
        'esp,idf',
        '--part-tool',
        os.path.join(testdir.tmpdir, 'gen_esp32part.py'),
        '--log-cli-level',
        'DEBUG',
        '--confirm-target-elf-sha256',
        'y',
    )

    result.assert_outcomes(passed=2)

    set_app_cache_i = first_index_of_messages(
        re.compile(r'^set port-app cache:.+hello_world_esp32[\\/]build$', re.MULTILINE),
        caplog.messages,
    )
    hit_app_cache_i = first_index_of_messages(
        re.compile(r'^hit port-app cache:.+hello_world_esp32[\\/]build$', re.MULTILINE),
        caplog.messages,
        set_app_cache_i + 1,
    )
    first_index_of_messages(
        re.compile(r'Confirmed target elf file sha256 the same as your local one\.$', re.MULTILINE),
        caplog.messages,
        hit_app_cache_i + 1,
    )


@pytest.mark.copy_fixture('hello_world_esp32')
def test_different_build_dir(testdir):
    os.rename(
        os.path.join(testdir.tmpdir, 'hello_world_esp32', 'build'),
        os.path.join(testdir.tmpdir, 'hello_world_esp32', 'test_new_name'),
    )

    testdir.makepyfile("""
        import pytest

        def test_multi_dut_app(app, dut):
            assert app.target == 'esp32'
            assert app.binary_path.endswith('test_new_name')
    """)

    result = testdir.runpytest(
        '-s',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32'),
        '--build-dir',
        'test_new_name',
        '--embedded-services',
        'idf',
    )

    result.assert_outcomes(passed=1)

    result = testdir.runpytest(
        '-s',
        '--app-path',
        os.path.join(testdir.tmpdir, 'hello_world_esp32'),
        '--build-dir',
        os.path.join(testdir.tmpdir, 'hello_world_esp32', 'test_new_name'),
        '--embedded-services',
        'idf',
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32', 'hello_world_esp32c3', 'gen_esp32part.py')
def test_multi_dut_read_flash(testdir):
    testdir.makepyfile(r"""
        import os
        import pytest
        import pexpect

        def test_multi_dut_read_flash(app, serial, dut):
            dut[0].expect('Hash of data verified.', timeout=5)
            dut[0].expect_exact('Hello world!', timeout=5)

            dut[1].expect('Hash of data verified.', timeout=5)
            dut[1].expect_exact('Hello world!', timeout=5)

            serial[0].dump_flash(partition='phy_init', output='./test_0.bin')
            serial[1].dump_flash(partition='phy_init', output='./test_1.bin')
            assert os.path.getsize('./test_0.bin') == app[0].partition_table['phy_init']['size']
            assert os.path.getsize('./test_1.bin') == app[1].partition_table['phy_init']['size']

            dut[0].expect_exact('Hello world!', timeout=5)
            dut[1].expect_exact('Hello world!', timeout=5)
    """)

    result = testdir.runpytest(
        '-s',
        '--count',
        2,
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}|{os.path.join(testdir.tmpdir, "hello_world_esp32c3")}',
        '--embedded-services',
        'esp,idf',
        '--part-tool',
        os.path.join(testdir.tmpdir, 'gen_esp32part.py'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32', 'unit_test_app_idf', 'gen_esp32part.py')
def test_flash_another_app(testdir):
    testdir.makepyfile(
        r"""
        import pytest
        import pexpect

        from pytest_embedded_idf import IdfApp

        def test_flash_another_app(dut):
            dut.serial.flash(IdfApp('{}'))
            dut.expect('Hash of data verified.', timeout=5)
            dut.expect_exact('Hello world!', timeout=5)
    """.format(os.path.join(testdir.tmpdir, 'hello_world_esp32'))
    )

    result = testdir.runpytest(
        '-s',
        '--app-path',
        os.path.join(testdir.tmpdir, 'unit_test_app_idf'),
        '--build-dir',
        'build_esp32',
        '--embedded-services',
        'esp,idf',
        '--part-tool',
        os.path.join(testdir.tmpdir, 'gen_esp32part.py'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32', 'gen_esp32part.py')
def test_flash_with_no_elf_file(testdir):
    testdir.makepyfile(r"""
         import pytest
         import pexpect

         def test_flash_with_no_elf_file(dut):
             dut.expect('Hash of data verified.', timeout=5)
             dut.expect_exact('Hello world!', timeout=5)
     """)

    os.remove(os.path.join(testdir.tmpdir, 'hello_world_esp32', 'build', 'hello_world.elf'))

    result = testdir.runpytest(
        '-s',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}',
        '--embedded-services',
        'esp,idf',
        '--part-tool',
        os.path.join(testdir.tmpdir, 'gen_esp32part.py'),
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32')
def test_erase_all(testdir):
    testdir.makepyfile(r"""
        def test_detect_port(dut):
            for _ in range(3):
                dut.expect(r'Flash will be erased from 0x\d+ to 0x\d+')
            dut.expect('Hash of data verified.', timeout=5)
            dut.expect_exact('Hello world!', timeout=5)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}',
        '--target',
        'esp32',
        '--erase-all',
        'y',
    )

    result.assert_outcomes(passed=1)


@pytest.mark.copy_fixture('hello_world_esp32')
def test_erase_flash(testdir):
    testdir.makepyfile(r"""
        def test_detect_port(dut):
            dut.serial.erase_flash()
            dut.serial.flash()
            dut.expect('Hash of data verified.', timeout=5)
            dut.expect_exact('Hello world!', timeout=5)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}',
        '--target',
        'esp32',
    )

    result.assert_outcomes(passed=1)


@pytest.mark.skipif(platform.machine() != 'x86_64', reason='The test is intended to be run on an x86_64 machine.')
@pytest.mark.temp_disable_packages('pytest_embedded_serial')
@pytest.mark.copy_fixture('hello_world_linux')
def test_hello_world_linux(testdir):
    testdir.makepyfile(r"""
        import pytest

        def test_hello_world_linux(dut):
            with pytest.raises(ImportError):
                import pytest_embedded_serial

            dut.expect('Hello world!')
            dut.expect('Restarting')
    """)
    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_linux")}',
        '--target',
        'linux',
    )

    result.assert_outcomes(passed=1)


@pytest.mark.skipif(platform.machine() != 'x86_64', reason='The test is intended to be run on an x86_64 machine.')
@pytest.mark.copy_fixture('unit_test_app_linux')
def test_unity_tester_with_linux(testdir):
    testdir.makepyfile(r"""

    def test_unity_tester_with_linux(dut):
        dut.run_all_single_board_cases()
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "unit_test_app_linux")}',
        '--target',
        'linux',
        '--junitxml',
        'report.xml',
    )

    result.assert_outcomes(passed=1)

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '0'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '46'


@toolchain_required
@pytest.mark.parametrize(
    'coredump_type',
    [
        pytest.param('flash', marks=pytest.mark.copy_fixture('hello_world_esp32_coredump_flash')),
        pytest.param('uart', marks=pytest.mark.copy_fixture('hello_world_esp32_coredump_uart')),
    ],
)
def test_check_coredump(testdir, coredump_type, caplog, first_index_of_messages):
    testdir.makepyfile(rf"""
        import pexpect
        import pytest
        def test_check_coredump_{coredump_type}(dut):
            dut.expect(pexpect.TIMEOUT, timeout=3)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, f"hello_world_esp32_coredump_{coredump_type}")}',
        '--target',
        'esp32',
        '--log-cli-level',
        'INFO',
    )
    first_index_of_messages(
        re.compile('Please check coredump output file at:.+', re.MULTILINE),
        caplog.messages,
    )
    result.assert_outcomes(passed=1)


@toolchain_required
@pytest.mark.copy_fixture('hello_world_esp32c3_panic')
def test_check_panic(testdir, caplog, first_index_of_messages):
    testdir.makepyfile(r"""
        import pexpect
        import pytest

        def test_check_panic(dut):
            dut.expect(pexpect.TIMEOUT, timeout=3)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32c3_panic")}',
        '--target',
        'esp32c3',
        '--log-cli-level',
        'INFO',
    )
    first_index_of_messages(
        re.compile(r'Backtrace:\napp_main \(\) at /COMPONENT_MAIN_DIR/hello_world_main.c:17', re.MULTILINE),
        caplog.messages,
    )
    first_index_of_messages(
        re.compile(r'Please check decoded panic output file at:.+', re.MULTILINE),
        caplog.messages,
    )

    result.assert_outcomes(passed=1)


@toolchain_required
@pytest.mark.copy_fixture('hello_world_esp32c3_panic')
def test_skip_check_coredump(testdir, caplog, first_index_of_messages):
    testdir.makepyfile(r"""
        import pexpect
        import pytest

        def test_skip_check_coredump(dut):
            dut.expect(pexpect.TIMEOUT, timeout=5)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32c3_panic")}',
        '--skip-check-coredump',
        'True',
        '--log-cli-level',
        'INFO',
    )
    with pytest.raises(AssertionError):
        first_index_of_messages(
            re.compile(r'app_main \(\) at /COMPONENT_MAIN_DIR/hello_world_main.c:17', re.MULTILINE),
            caplog.messages,
        )

    result.assert_outcomes(passed=1)


def test_idf_parse_test_menu():
    s = """(1)\t"adc1 and i2s work with wifi" [adc][ignore]
(2)\t"I2C master write slave test" [i2c][test_env=UT_T2_I2C][timeout=150][multi_device]
\t(1)\t"i2c_master_write_test"
\t(2)\t"i2c_slave_read_test"
(3)\t"LEDC continue work after software reset" [ledc][multi_stage]
\t(1)\t"ledc_cpu_reset_test_first_stage"
\t(2)\t"ledc_cpu_reset_test_second_stage"
"""
    test_menu = IdfDut._parse_unity_menu_from_str(s)

    assert len(test_menu) == 3

    assert test_menu[0].name == 'adc1 and i2s work with wifi'
    assert test_menu[0].groups[0] == 'adc'
    assert test_menu[0].keywords[0] == 'ignore'

    assert test_menu[1].name == 'I2C master write slave test'
    assert test_menu[1].groups[0] == 'i2c'
    assert test_menu[1].type == 'multi_device'
    assert test_menu[1].attributes['test_env'] == 'UT_T2_I2C'
    assert test_menu[1].attributes['timeout'] == '150'
    assert test_menu[1].subcases[0]['index'] == 1
    assert test_menu[1].subcases[0]['name'] == 'i2c_master_write_test'
    assert test_menu[1].subcases[1]['index'] == 2
    assert test_menu[1].subcases[1]['name'] == 'i2c_slave_read_test'

    assert test_menu[2].name == 'LEDC continue work after software reset'
    assert test_menu[2].groups[0] == 'ledc'
    assert test_menu[2].type == 'multi_stage'
    assert test_menu[2].subcases[0]['index'] == 1
    assert test_menu[2].subcases[0]['name'] == 'ledc_cpu_reset_test_first_stage'
    assert test_menu[2].subcases[1]['index'] == 2
    assert test_menu[2].subcases[1]['name'] == 'ledc_cpu_reset_test_second_stage'


@pytest.mark.copy_fixture('hello_world_esp32')
def test_idf_multi_hard_reset_and_expect(testdir):
    testdir.makepyfile(r"""
        def test_idf_hard_reset_and_expect(dut):
            for _ in range(10):
                dut.serial.hard_reset()
                dut.expect_exact('Hello world!')
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}',
        '--log-cli-level',
        'DEBUG',
    )

    result.assert_outcomes(passed=1)


def test_select_to_run():
    from pytest_embedded_idf.unity_tester import IdfUnityDutMixin

    assert IdfUnityDutMixin._select_to_run(None, None, None, None, None, None)

    assert IdfUnityDutMixin._select_to_run(None, ['name_hello', 'name_world'], None, None, 'name_hello', None)

    assert not IdfUnityDutMixin._select_to_run(None, ['name_hello', 'name_world'], None, None, 'name_hel', None)

    assert IdfUnityDutMixin._select_to_run(None, None, {'red': 255}, None, None, {'red': 255, 'green': 10, 'blue': 33})

    assert not IdfUnityDutMixin._select_to_run(
        None, None, {'red': 25}, None, None, {'red': 255, 'green': 10, 'blue': 33}
    )

    assert IdfUnityDutMixin._select_to_run(
        None, None, {'red': 255, 'green': 10}, None, None, {'red': 255, 'green': 10, 'blue': 33}
    )

    assert not IdfUnityDutMixin._select_to_run(
        None, None, {'red': 255, 'green': 0}, None, None, {'red': 255, 'green': 10, 'blue': 33}
    )

    assert IdfUnityDutMixin._select_to_run([['hello']], None, None, ['hello', 'world'], None, None)

    assert not IdfUnityDutMixin._select_to_run([['!hello']], None, None, ['hello', 'world'], None, None)

    assert not IdfUnityDutMixin._select_to_run([['hello', '!world']], None, None, ['hello', 'world'], None, None)

    assert IdfUnityDutMixin._select_to_run(
        [['hello', '!world'], ['sun']], None, None, ['hello', 'world', 'sun'], None, None
    )

    assert IdfUnityDutMixin._select_to_run([['hello', '!w']], None, None, ['hello', 'world'], None, None)


@pytest.mark.parametrize('reset', [True, False])
@pytest.mark.copy_fixture('unit_test_app_idf')
def test_dut_run_all_single_board_cases(testdir, reset):
    testdir.makepyfile(rf"""
        def test_dut_run_all_single_board_cases(dut):
            dut.run_all_single_board_cases(timeout=10, reset={reset})
    """)
    testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'unit_test_app_idf'),
        '--build-dir',
        'build_esp32c3',
        '--log-cli-level',
        'DEBUG',
        '--junitxml',
        'report.xml',
    )

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '2'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '3'

    testcases = junit_report.findall('.//testcase')
    assert testcases[0].attrib['name'] == 'normal_case_pass'
    assert testcases[1].attrib['name'] == 'normal_case_crash'
    assert testcases[2].attrib['name'] == 'normal_case_stuck'
    assert testcases[3].attrib['name'] == 'normal_case_pass_auto_reset'
    assert testcases[4].attrib['name'] == 'multiple_stages_test'

    assert 10 < float(testcases[1].attrib['time']) < 10.1
    assert 'Guru Meditation Error' in testcases[1][0].attrib['message']
    assert 'normal case stuck: infinite loop' in testcases[2][0].attrib['message']


@pytest.mark.copy_fixture('unit_test_app_idf')
def test_dut_run_all_single_board_cases_group(testdir):
    testdir.makepyfile(r"""
        def test_dut_run_all_single_board_cases(dut):
            dut.run_all_single_board_cases(group="normal_case", timeout=10)
    """)
    testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'unit_test_app_idf'),
        '--build-dir',
        'build_esp32',
        '--log-cli-level',
        'DEBUG',
        '--junitxml',
        'report.xml',
    )

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '2'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '2'


@pytest.mark.copy_fixture('unit_test_app_idf')
def test_dut_run_all_single_board_cases_invert_group(testdir):
    testdir.makepyfile(r"""
        def test_dut_run_all_single_board_cases(dut):
            dut.run_all_single_board_cases(group="!normal_case", timeout=10)
    """)
    testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'unit_test_app_idf'),
        '--build-dir',
        'build_esp32',
        '--junitxml',
        'report.xml',
    )

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '0'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '1'


@pytest.mark.copy_fixture('unit_test_app_idf')
def test_dut_run_all_single_board_cases_by_names(testdir):
    testdir.makepyfile(r"""
        def test_dut_run_all_single_board_cases(dut):
            dut.run_all_single_board_cases(
                name=["normal_case_pass", "multiple_stages_test"]
            )
    """)
    testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        os.path.join(testdir.tmpdir, 'unit_test_app_idf'),
        '--build-dir',
        'build_esp32',
        '--junitxml',
        'report.xml',
    )

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '0'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '2'

    for testcase in junit_report.findall('testcase'):
        assert testcase.attrib['is_unity_case'] == '1'


@pytest.mark.copy_fixture('unit_test_app_idf')
def test_unity_test_case_runner_without_reset(testdir):
    testdir.makepyfile(r"""
        def test_unity_test_case_runner_without_reset(unity_tester):
            pass_case = unity_tester.test_menu[0]
            stuck_case = unity_tester.test_menu[2]
            multi_dev_case = unity_tester.test_menu[-1]
            unity_tester.run_normal_case(pass_case, timeout=5)
            unity_tester.run_normal_case(stuck_case, timeout=5)
            unity_tester.run_multi_dev_case(multi_dev_case, timeout=5)
    """)

    testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--count',
        2,
        '--app-path',
        os.path.join(testdir.tmpdir, 'unit_test_app_idf'),
        '--build-dir',
        'build_esp32|build_esp32c3',
        '--junitxml',
        'report.xml',
    )

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '1'
    assert junit_report.attrib['skipped'] == '1'
    assert junit_report.attrib['tests'] == '1'


@pytest.mark.copy_fixture('unit_test_app_idf')
def test_unity_test_case_runner_with_reset(testdir):
    testdir.makepyfile(r"""
        def test_unity_test_case_runner_without_reset(unity_tester):
            pass_case = unity_tester.test_menu[0]
            stuck_case = unity_tester.test_menu[2]
            multi_dev_case = unity_tester.test_menu[-1]
            unity_tester.run_normal_case(pass_case, timeout=5)
            unity_tester.run_normal_case(stuck_case, timeout=5)
            unity_tester.run_multi_dev_case(multi_dev_case, reset=True, timeout=5)
    """)

    testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--count',
        2,
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "unit_test_app_idf")}',
        '--build-dir',
        'build_esp32|build_esp32c3',
        '--junitxml',
        'report.xml',
    )

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '1'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '2'


@pytest.mark.copy_fixture('hello_world_esp32')
def test_erase_all_with_port_cache(testdir):
    testdir.makepyfile(r"""
        def test_erase_all_with_port_cache_case1(dut):
            dut.expect('Hash of data verified.', timeout=5)
            dut.expect_exact('Hello world!', timeout=5)

        def test_erase_all_with_port_cache_case2(dut):
            dut.expect('Hash of data verified.', timeout=5)
            dut.expect_exact('Hello world!', timeout=5)
    """)

    result = testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "hello_world_esp32")}',
        '--target',
        'esp32',
        '--erase-all',
        'y',
    )

    result.assert_outcomes(passed=2)


@pytest.mark.copy_fixture('unit_test_app_idf')
def test_preserve_python_tests_with_failures(testdir):
    testdir.makepyfile(r"""
        def test_python_case(dut):
            dut.run_all_single_board_cases(
                name=["normal_case_pass", "normal_case_crash", "multiple_stages_test"]
            )
    """)

    testdir.runpytest(
        '-s',
        '--embedded-services',
        'esp,idf',
        '--app-path',
        f'{os.path.join(testdir.tmpdir, "unit_test_app_idf")}',
        '--build-dir',
        'build_esp32c3',
        '--junitxml',
        'report.xml',
        '--unity-test-report-mode',
        'merge',
    )

    junit_report = ET.parse('report.xml').getroot()[0]

    assert junit_report.attrib['errors'] == '0'
    assert junit_report.attrib['failures'] == '1'
    assert junit_report.attrib['skipped'] == '0'
    assert junit_report.attrib['tests'] == '2'

    assert junit_report[0].attrib['is_unity_case'] == '0'  # Python test case
    for testcase in junit_report[1:]:
        assert testcase.attrib['is_unity_case'] == '1'
    assert junit_report[2].attrib['name'] == 'normal_case_crash'
    assert junit_report[2].find('failure') is not None


def test_skip_if_soc(testdir, copy_mock_esp_idf, monkeypatch):  # noqa: ARG001
    monkeypatch.setenv('IDF_PATH', str(testdir))
    from esp_bool_parser import SOC_HEADERS, SUPPORTED_TARGETS

    def run_test_for_condition(condition, condition_func):
        to_skip = sum([1 for t in SUPPORTED_TARGETS if condition_func(SOC_HEADERS[t])])
        to_pass = len(SUPPORTED_TARGETS) - to_skip
        testdir.makepyfile(f"""
            import pytest
            from esp_bool_parser.constants import SUPPORTED_TARGETS

            @pytest.mark.skip_if_soc("{condition}")
            @pytest.mark.parametrize('target', SUPPORTED_TARGETS, indirect=True)
            def test_skip_if_for_condition():
                pass
        """)

        result = testdir.runpytest('-s', '--embedded-services', 'esp,idf')
        result.assert_outcomes(passed=to_pass, skipped=to_skip)

    for c, cf in [
        ('SOC_A == 1', lambda h: h['SOC_A'] == 1),
        ('SOC_A == 1 or SOC_B == 1', lambda h: h['SOC_A'] == 1 or h['SOC_B'] == 1),
        ('SOC_A == 1 and SOC_B == 1', lambda h: h['SOC_A'] == 1 and h['SOC_B'] == 1),
        ('SOC_A == 1 or SOC_B == 1 and SOC_C == 1', lambda h: h['SOC_A'] == 1 or (h['SOC_B'] == 1 and h['SOC_C'] == 1)),
        (
            'SOC_A == 1 and SOC_B == 0 or SOC_C == 1 ',
            lambda h: (h['SOC_A'] == 1 and h['SOC_B'] == 0) or h['SOC_C'] == 1,
        ),
    ]:
        run_test_for_condition(c, cf)


def test_soc_filtered_targets(testdir, copy_mock_esp_idf, monkeypatch):  # noqa: ARG001
    monkeypatch.setenv('IDF_PATH', str(testdir))
    from pytest_embedded_idf.utils import soc_filtered_targets

    assert soc_filtered_targets('SOC_A == 1') == ['esp32c3', 'esp32s3', 'esp32c6', 'esp32c5']
    assert soc_filtered_targets('SOC_A == 1 or SOC_B == 1') == [
        'esp32',
        'esp32c3',
        'esp32s3',
        'esp32c2',
        'esp32c6',
        'esp32h2',
        'esp32c5',
    ]
    assert soc_filtered_targets('SOC_A == 1', 'all') == ['esp32c3', 'esp32s3', 'esp32c6', 'esp32c5']
    assert soc_filtered_targets('SOC_A == 1', targets='supported_targets') == ['esp32c3', 'esp32s3', 'esp32c6']
    assert soc_filtered_targets('SOC_A == 1', targets='preview_targets') == ['esp32c5']


def test_skip_if_soc_target_in_args(testdir, copy_mock_esp_idf, monkeypatch):  # noqa: ARG001
    monkeypatch.setenv('IDF_PATH', str(testdir))

    def run_pytest_with_target(target):
        count = len(target.split('|'))
        return testdir.runpytest('--embedded-services', 'esp,idf', '--target', target, '--count', count)

    testdir.makepyfile("""
        import pytest

        @pytest.mark.skip_if_soc("SOC_A == 1")
        def test_from_args():
            pass

    """)

    for target, expected, warns in [
        ('auto', {'passed': 1, 'failed': 0, 'skipped': 0}, True),
        ('esp32|esp32', {'passed': 1, 'failed': 0, 'skipped': 0}, True),
        ('esp32', {'passed': 1, 'failed': 0, 'skipped': 0}, False),
        ('esp32c3', {'passed': 0, 'failed': 0, 'skipped': 1}, False),
    ]:
        result = run_pytest_with_target(target)
        result.assert_outcomes(**expected)
        assert ('Ignoring pytest.mark.skip_if_soc' in result.stdout.str()) is warns


def test_idf_parametrize_basic(testdir, copy_mock_esp_idf, monkeypatch):  # noqa: ARG001
    """Test basic parametrize functionality"""
    monkeypatch.setenv('IDF_PATH', str(testdir))
    from pytest_embedded_idf.utils import idf_parametrize

    @idf_parametrize('param', ['value1', 'value2'], indirect=True)
    def test_func():
        pass

    markers = [mark for mark in test_func.pytestmark if mark.name == 'parametrize']
    assert markers == [
        (
            pytest.mark.parametrize(
                'param',
                [pytest.param(*('value1',), marks=(), id=None), pytest.param(*('value2',), marks=(), id=None)],
                indirect=True,
            )
        ).mark
    ]


def test_idf_parametrize_with_target(testdir, copy_mock_esp_idf, monkeypatch):  # noqa: ARG001
    """Test parametrize with target expansion"""
    monkeypatch.setenv('IDF_PATH', str(testdir))
    from esp_bool_parser import PREVIEW_TARGETS, SUPPORTED_TARGETS
    from pytest_embedded_idf.utils import idf_parametrize

    @idf_parametrize(
        'target,param',
        [('esp32', 'explicit'), ('supported_targets', 'supported'), ('preview_targets', 'preview')],
        indirect=True,
    )
    def test_func():
        pass

    markers = [mark for mark in test_func.pytestmark if mark.name == 'parametrize']
    expected_params = (
        [pytest.param('esp32', 'explicit', marks=(), id=None)]
        + [pytest.param(target, 'supported', marks=(), id=None) for target in SUPPORTED_TARGETS]
        + [pytest.param(target, 'preview', marks=(), id=None) for target in PREVIEW_TARGETS]
    )
    assert markers == [pytest.mark.parametrize('target,param', expected_params, indirect=True).mark]


@pytest.mark.parametrize(
    'marks, expected_marks',
    [
        (pytest.mark.skip(reason='test'), (pytest.mark.skip(reason='test'),)),
        (
            (pytest.mark.skip(reason='test'), pytest.mark.skip(reason='wait for fix')),
            (pytest.mark.skip(reason='test'), pytest.mark.skip(reason='wait for fix')),
        ),
    ],
)
def test_idf_parametrize_with_markers(testdir, copy_mock_esp_idf, monkeypatch, marks, expected_marks):  # noqa: ARG001
    """Test parametrize with pytest markers"""
    monkeypatch.setenv('IDF_PATH', str(testdir))
    from pytest_embedded_idf.utils import idf_parametrize

    @idf_parametrize('param,markers', [('something', marks)], indirect=True)
    def test_func():
        pass

    markers = [mark for mark in test_func.pytestmark if mark.name == 'parametrize']
    expected_params = [pytest.param('something', marks=expected_marks, id=None)]
    assert markers == [pytest.mark.parametrize('param', expected_params, indirect=True).mark]


def test_idf_parametrize_invalid_params(testdir, copy_mock_esp_idf, monkeypatch):  # noqa: ARG001
    """Test parametrize with invalid parameters"""
    monkeypatch.setenv('IDF_PATH', str(testdir))
    from pytest_embedded_idf.utils import idf_parametrize

    with pytest.raises(ValueError):

        @idf_parametrize('', [])
        def test_func():
            pass


def test_multi_dev_merge_data_target():
    from pytest_embedded_idf.unity_tester import MultiDevRunTestManager

    merged_dup = MultiDevRunTestManager.get_merge_data(
        [
            {'name': 'case_a', 'result': 'PASS', 'time': 1.0, 'app_path': '/a', 'target': 'esp32'},
            {'name': 'case_a', 'result': 'PASS', 'time': 2.0, 'app_path': '/a', 'target': 'esp32'},
        ]
    )
    assert merged_dup['target'] == 'esp32|esp32'

    merged_partial = MultiDevRunTestManager.get_merge_data(
        [
            {'name': 'case_b', 'result': 'PASS', 'time': 1.0, 'app_path': '/a'},
            {'name': 'case_b', 'result': 'PASS', 'time': 1.5, 'app_path': '/b', 'target': 'esp32s3'},
        ]
    )
    assert merged_partial['target'] == '|esp32s3'

    merged_none = MultiDevRunTestManager.get_merge_data(
        [
            {'name': 'case_c', 'result': 'PASS', 'time': 1.0, 'app_path': '/a'},
            {'name': 'case_c', 'result': 'PASS', 'time': 1.0, 'app_path': '/b'},
        ]
    )
    assert 'target' not in merged_none
