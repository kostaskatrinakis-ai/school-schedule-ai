from __future__ import annotations

import unittest
from datetime import date

from src.services.period_times import (
    export_period_label,
    inline_period_label,
    period_time_range,
    period_windows,
)


class TestPeriodTimes(unittest.TestCase):
    def test_standard_bell_schedule_labels(self):
        self.assertEqual(period_time_range(1), "08:15-09:00")
        self.assertEqual(period_time_range(2), "09:05-09:50")
        self.assertEqual(period_time_range(3), "10:00-10:45")
        self.assertEqual(period_time_range(4), "10:55-11:40")
        self.assertEqual(period_time_range(5), "11:50-12:35")
        self.assertEqual(period_time_range(6), "12:40-13:25")
        self.assertEqual(period_time_range(7), "13:30-14:10")
        self.assertEqual(inline_period_label(7), "7η ώρα (13:30-14:10)")
        self.assertEqual(export_period_label(1), "1η (08:15-09:00)")

    def test_period_windows_use_non_uniform_breaks(self):
        windows = period_windows(date(2026, 5, 25), [1, 2, 3, 4, 5, 6, 7])

        self.assertEqual(windows[0][1].strftime("%H:%M"), "08:15")
        self.assertEqual(windows[1][1].strftime("%H:%M"), "09:05")
        self.assertEqual(windows[2][1].strftime("%H:%M"), "10:00")
        self.assertEqual(windows[-1][2].strftime("%H:%M"), "14:10")


if __name__ == "__main__":
    unittest.main()
