# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Report a Problem says why a program failed on the graphics card, in the driver's own words (gpu_events.py): CUDA says only
"error 719", NVIDIA's driver writes the reason to Windows' event log. Four reports of 719 (December 2026) could not say it."""
import datetime
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import engine_report, gpu_events  # noqa: E402

EVENT = ("<Event xmlns='http://schemas.microsoft.com/win/2004/08/events/event'><System><Provider Name='%s'/><EventID Qualifiers='0'>%d</EventID>"
         "<TimeCreated SystemTime='%s'/><Computer>SOMEBODYS-PC</Computer><Security/></System><EventData>%s<Binary>0000</Binary></EventData></Event>")


def event(number, when, *texts, source='nvlddmkm'):
    return EVENT % (source, number, when, ''.join('<Data>%s</Data>' % t for t in texts))


LOG = ''.join([
    event(4101, '2026-12-23T22:35:58.10Z', 'nvlddmkm', '', source='Display'),
    event(153, '2026-12-23T22:35:53.95Z', '\\Device\\Video3', 'Error occurred on GPUID: 100'),
    event(13, '2026-12-23T22:35:53.90Z', '\\Device\\Video3', 'Graphics Exception: ESR 0x504730=0x304000e 0x504734=0x4'),
    event(13, '2026-12-23T22:35:53.90Z', '\\Device\\Video3', 'Graphics SM Global Exception on (GPC 0, TPC 0, SM 0): Multiple Warp Errors'),
    event(13, '2026-12-23T22:35:53.90Z', '\\Device\\Video3', 'Graphics SM Warp Exception on (GPC 0, TPC 0, SM 0): Illegal Instruction Encoding'),
    event(13, '2026-12-23T22:35:53.90Z', '\\Device\\Video3', 'Graphics SM Warp Exception on (GPC 3, TPC 1, SM 1): Illegal Instruction Encoding'),
    event(13, '2026-12-21T02:59:57.00Z', '\\Device\\Video3', 'Graphics SM Warp Exception on (GPC 0, TPC 4, SM 1): Out Of Range Address'),
])
FIVE_HOURS_BACK = datetime.timedelta(hours=-5)


class GpuEvents(unittest.TestCase):
    def test_the_reason_first_and_each_moment_once(self):
        self.assertEqual(gpu_events.summary(gpu_events.parsed(LOG), offset=FIVE_HOURS_BACK),
                         '2026-12-23 17:35:53 Illegal Instruction Encoding (2), Multiple Warp Errors, Windows restarted the display driver, '
                         '153 Error occurred on GPUID: 100; 2026-12-20 21:59:57 Out Of Range Address')

    def test_a_launch_without_memory_for_its_stacks_is_said_in_words(self):
        # The tester's log, 2026-12-24: every one of its failures was this pair.
        log = event(13, '2026-12-23T22:38:37.10Z', '\\Device\\Video8', 'Graphics Exception: SKEDCHECK05_LOCAL_MEMORY_TOTAL_SIZE failed') + \
            event(153, '2026-12-23T22:38:37.12Z', '\\Device\\Video8', 'Error occurred on GPUID: c00')
        self.assertEqual(gpu_events.summary(gpu_events.parsed(log), offset=datetime.timedelta(0)),
                         "2026-12-23 22:38:37 SKEDCHECK05_LOCAL_MEMORY_TOTAL_SIZE failed (no memory for a program's stacks), "
                         '153 Error occurred on GPUID: c00')

    def test_nothing_of_the_computer_is_taken(self):
        self.assertNotIn('SOMEBODYS', repr(gpu_events.parsed(LOG)))

    def test_many_moments_are_the_newest_and_a_count(self):
        events = [(datetime.datetime(2026, 12, 1 + k), 'Out Of Range Address') for k in range(9)]
        said = gpu_events.summary(events, most=2, offset=datetime.timedelta(0))
        self.assertEqual(said, '2026-12-09 00:00:00 Out Of Range Address; 2026-12-08 00:00:00 Out Of Range Address; and 7 earlier')

    def test_none_is_said_and_a_log_that_cannot_be_asked_is_not(self):
        with mock.patch.object(gpu_events, '_query', return_value=''):
            self.assertEqual(gpu_events.driver_errors(), 'none in the last 7 days')
        with mock.patch.object(gpu_events, '_query', return_value=None):
            self.assertEqual(gpu_events.driver_errors(), '')
        self.assertEqual(gpu_events.parsed('<Event not closed'), [])

    def test_the_report_has_them_after_the_card(self):
        with mock.patch.object(gpu_events, 'scheduling', return_value='on'), mock.patch.object(gpu_events, 'driver_errors', return_value='none in the last 7 days'):
            labels = [label for label, _ in engine_report.setup()]
        at = labels.index('Graphics card')
        self.assertEqual(labels[at + 1:at + 3], ['Hardware-accelerated GPU scheduling', "The graphics driver's own errors"])

    def test_asking_it_changes_nothing(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/gpu_events.py').read_text(encoding='utf-8')
        self.assertIn("'qe', 'System'", source)  # a query, never clear-log or an export
        for word in ("'cl'", "'epl'", 'winreg', 'SetValue'):
            self.assertNotIn(word, source)


if __name__ == '__main__':
    unittest.main()
