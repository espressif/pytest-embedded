#####################
 Expecting Functions
#####################

In embedded testing, most test steps involve sending input to a device and verifying the output received on the serial port or console. ``pytest-embedded`` provides core expectation methods on the ``dut`` fixture:

-  :func:`~pytest_embedded.dut.Dut.expect`
-  :func:`~pytest_embedded.dut.Dut.expect_exact`
-  :class:`~pytest_embedded.group.DutGroup` (multi-DUT synchronization)
-  :func:`~pytest_embedded.dut.Dut.expect_unity_test_output`

All expectation functions accept the following common keyword arguments:

-  ``timeout``: Maximum waiting time in seconds (default: 30 seconds). Raises :obj:`pexpect.TIMEOUT` if the pattern is not matched before timeout expires.
-  ``expect_all``: When matching a list of patterns, requires all patterns to match if set to ``True`` (default: ``False``).
-  ``not_matching``: A pattern that must **not** appear in the output. If this pattern appears while waiting for the expected pattern, a :obj:`ValueError` is raised immediately (default: ``None``).
-  ``return_what_before_match``: Returns the raw bytes received before the matched pattern instead of a match object (default: ``False``). Cannot be used together with ``expect_all``.

*****************************************
 :func:`~pytest_embedded.dut.Dut.expect`
*****************************************

Matches a regular expression or string against the incoming buffer.

The ``pattern`` argument can be:

-  A :obj:`str` or :obj:`bytes` (automatically compiled into a regex)
-  A compiled regular expression object (:obj:`re.compile`)
-  A list of any of the above types

Basic Usage
===========

.. code:: python

   import re


   def test_basic_expect(dut):
       dut.write(b"reboot\r\n")

       # Match plain string, bytes, regex, or compiled pattern
       dut.expect("Restarting")
       dut.expect(b"Booting")
       dut.expect(r"Chip revision: v\d+\.\d+")
       dut.expect(re.compile(b"App version: [0-9.]+"))

Capturing Groups
================

When a pattern matches successfully, :func:`~pytest_embedded.dut.Dut.expect` returns a :obj:`re.Match` object:

.. code:: python

   def test_capture_groups(redirect, dut):
       with redirect():
           print("IP address: 192.168.1.100")

       match = dut.expect(r"IP address: (\d+\.\d+\.\d+\.\d+)")
       ip_addr = match.group(1).decode("utf-8")
       assert ip_addr == "192.168.1.100"

Matching a List of Patterns
===========================

You can pass a list of patterns. By default, the function succeeds when **any** pattern in the list matches:

.. code:: python

   def test_match_any(dut):
       # Succeeds as soon as either "SUCCESS" or "OK" is received
       dut.expect(["SUCCESS", "OK"])

If you set ``expect_all=True``, the function waits until **all** patterns in the list have been matched:

.. code:: python

   def test_match_all(dut):
       dut.expect(["Connected to Wi-Fi", "Obtained IP", "Starting server"], expect_all=True)

Reading Text Before Match
=========================

Use ``return_what_before_match=True`` to retrieve the bytes received before the matched pattern:

.. code:: python

   def test_read_before(redirect, dut):
       with redirect():
           print("device_id=ESP32_A1B2C3 ready")

       # Returns b"device_id=ESP32_A1B2C3 "
       raw_bytes = dut.expect("ready", return_what_before_match=True)
       assert b"device_id=ESP32_A1B2C3" in raw_bytes

.. tip::

   Using ``return_what_before_match=True`` is significantly faster than using regex greedy capture groups like ``(.*)pattern``, because it avoids expensive backtracking.

Handling Timeouts and EOF
=========================

You can expect :obj:`pexpect.TIMEOUT` or :obj:`pexpect.EOF` to inspect the buffered output:

.. code:: python

   import pexpect


   def test_timeout_buffer(dut):
       dut.write(b"slow_task\n")

       # Returns all bytes accumulated before timeout occurred
       buffer_content = dut.expect(pexpect.TIMEOUT, timeout=5)
       assert b"Still processing" in buffer_content

***********************************************
 :func:`~pytest_embedded.dut.Dut.expect_exact`
***********************************************

Matches exact string or byte sequences without regex compilation.

Use :func:`~pytest_embedded.dut.Dut.expect_exact` whenever you are looking for a fixed literal string. It is faster than regex matching and does not require escaping special characters (such as ``[``, ``]``, ``(``, ``)``, or ``.``).

.. code:: python

   def test_expect_exact(dut):
       # No regex escaping needed for parentheses or dots
       dut.expect_exact("Version (v1.2.3)")
       dut.expect_exact(b"[WiFi] Connected successfully.")

Like :func:`~pytest_embedded.dut.Dut.expect`, it also accepts a list of patterns:

.. code:: python

   def test_expect_exact_list(dut):
       dut.expect_exact(["Ready.", "System idle."])

.. _multi-dut-synchronization:

***************************
 Multi-DUT Synchronization
***************************

When you use ``--count N`` (or equivalent), each board has its own serial stream and its own :class:`~pytest_embedded.dut.Dut` instance. Waiting for readiness on each device with separate ``expect`` calls works, but:

-  Sequential calls use **per-call** timeouts, so two ``expect_exact(..., timeout=120)`` lines can behave like a much larger wall-clock budget than a single 120s deadline.
-  The **slowest** device should not delay matching on others more than your chosen global timeout.

:class:`~pytest_embedded.group.DutGroup`
========================================

``DutGroup`` is a transparent proxy: **every method** available on a single :class:`~pytest_embedded.dut.Dut` can be called on the group. The call runs on all members **in parallel** and returns a list of per-DUT results.

When you use ``--count N`` with N > 1, the ``dut`` fixture is **already a** ``DutGroup`` — you can call group methods on it directly:

.. code:: python

   def test_two_boards(dut):
       # dut is a DutGroup -- use it directly
       dut.expect_exact("[READY]", timeout=120)

       # Individual DUTs are accessible by index
       dut[0].write("hello from master")
       dut[1].write("hello from slave")

You can also construct a ``DutGroup`` manually from individual DUTs if you need a subset or custom naming:

.. code:: python

   from pytest_embedded import DutGroup

   def test_two_boards(dut):
       group = DutGroup(dut[0], dut[1], names=("ap", "client"))

It is also available as ``Dut.DutGroup`` for discoverability.

expect / expect_exact
---------------------

``expect`` and ``expect_exact`` support both **broadcast** (one pattern for all DUTs) and **per-DUT** patterns (N patterns for N DUTs), all running in parallel:

.. code:: python

   # Broadcast -- same pattern to every DUT
   group.expect_exact("[READY]", timeout=120)

   # Per-DUT patterns -- one per DUT, in constructor order
   group.expect_exact("[AP] ready", "[CLIENT] ready", timeout=120)

   # Regex -- also supports broadcast and per-DUT forms
   results = group.expect(r"IP=(\S+)", timeout=10)
   ip0 = results[0].group(1).decode()
   ip1 = results[1].group(1).decode()

   # Same as :class:`~pytest_embedded.dut.Dut`: a single pattern may use the keyword form
   group.expect_exact(pattern="[READY]", timeout=120)

Other methods
-------------

Any other :class:`~pytest_embedded.dut.Dut` method called on the group is forwarded with the **same arguments** to every DUT in parallel:

.. code:: python

   group.write(ssid)

For per-DUT arguments on non-expect methods, index into the group:

.. code:: python

   group[0].write(ap_config)
   group[1].write(client_config)

If a proxied method returns a context manager on each DUT, the returned list also acts as a combined context manager so ``with group.<method>():`` enters and exits every DUT together.

Container protocol
------------------

``DutGroup`` supports indexing, iteration, and length:

.. code:: python

   group[0]        # first DUT
   group[-1]       # last DUT
   len(group)      # number of DUTs
   list(group)     # iterate over DUTs
   group.duts      # underlying tuple (read-only)

Non-callable attributes are returned as a list:

.. code:: python

   procs = group.pexpect_proc  # [proc_0, proc_1, ...]

Names and clearer errors
------------------------

Pass optional **member** labels and an optional **group** label so logs and failures are easy to read:

.. code:: python

   group = DutGroup(*dut, names=("ap", "client"), group_name="wifi_ap")
   # group.names -> ("ap", "client"); group.group_name -> "wifi_ap"

If you omit ``names``, members default to ``dut-0``, ``dut-1``, … (aligned with per-DUT log file names when using ``--count``).

When any parallel call fails on one DUT, pytest-embedded raises :exc:`pytest_embedded.group.DutGroupMemberError`. Its message and attributes identify the member (``member_name``, ``member_index``) and group (``group_name``), and the original error (for example :exc:`pexpect.TIMEOUT`) is chained as :attr:`__cause__`. A structured line is also written to the Python logger at ERROR (including the underlying exception context).

Full example
------------

.. code:: python

   def test_wifi_ap(dut):
       # dut is already a DutGroup in multi-DUT mode

       # Phase 1: wait for both devices to be ready
       dut.expect_exact("[READY]", timeout=120)

       # Phase 2: exchange SSID
       dut.expect_exact("Send SSID:", timeout=10)
       dut.write(ap_ssid)

       # Phase 3: exchange password
       dut.expect_exact("Send Password:", timeout=10)
       dut.write(ap_password)

       # Phase 4: verify connection
       results = dut.expect(r"IP=(\S+)", timeout=30)
       for r in results:
           assert r.group(1) != b""

Phase synchronization
=====================

``DutGroup`` methods can be called **multiple times** in one test to synchronize phases. Each call blocks until every DUT has matched before continuing. After a successful match, those substrings are consumed from each DUT's buffer; emit new output for the next phase.

.. code:: python

   group = DutGroup(*dut)
   group.expect_exact("Init OK", timeout=30)
   group.expect_exact("Server started", timeout=10)
   group.expect_exact("Connected", timeout=60)

.. note::

   If one DUT fails, pending work is cancelled where possible; expects that have already started may still run until they match or time out, because pexpect cannot always be interrupted from another thread. The failure is reported as :exc:`~pytest_embedded.group.DutGroupMemberError` with the underlying error as :attr:`~BaseException.__cause__`.

***********************************************************
 :func:`~pytest_embedded.dut.Dut.expect_unity_test_output`
***********************************************************

Parses `Unity test framework <https://github.com/ThrowTheSwitch/Unity>`_ results printed by C firmware running on the target.

Features:

-  Parses individual Unity test cases, assertions, and summaries.
-  Automatically raises an :obj:`AssertionError` if any Unity test case fails.
-  Generates a JUnit XML test report and merges it into the pytest report when ``--junitxml`` is used.

.. code:: python

   def test_firmware_unit_tests(dut):
       # Instruct firmware to execute unit tests
       dut.write(b"run_all_tests\r\n")

       # Wait for and validate Unity test suite completion
       dut.expect_unity_test_output(timeout=120)

Additional arguments for :func:`~pytest_embedded.dut.Dut.expect_unity_test_output`:

-  ``timeout``: Test suite timeout in seconds (default: 60 seconds).
-  ``remove_asci_escape_code``: Strips ANSI color escape sequences from the console before parsing (default: ``True``).
-  ``extra_before``: Prepends additional log text read previously to the buffer.

To customize reported Unity case names or read parsed Unity case results from ``item.stash``, see :doc:`hooks`.
