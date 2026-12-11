from __future__ import annotations

from datetime import date, datetime, time, timedelta


STANDARD_TEACHING_PERIODS: tuple[tuple[int, time, time], ...] = (
    (1, time(8, 15), time(9, 0)),
    (2, time(9, 5), time(9, 50)),
    (3, time(10, 0), time(10, 45)),
    (4, time(10, 55), time(11, 40)),
    (5, time(11, 50), time(12, 35)),
    (6, time(12, 40), time(13, 25)),
    (7, time(13, 30), time(14, 10)),
)


def _minutes(clock: time) -> int:
    return (clock.hour * 60) + clock.minute


def _clock_from_minutes(minutes: int) -> time:
    normalized = minutes % (24 * 60)
    return time(normalized // 60, normalized % 60)


def period_values(periods_per_day: int) -> list[int]:
    count = max(int(periods_per_day or 0), 0)
    return list(range(1, count + 1))


def period_range(period: int) -> tuple[time, time]:
    period_number = max(int(period or 1), 1)
    for candidate, start, end in STANDARD_TEACHING_PERIODS:
        if candidate == period_number:
            return start, end

    last_period, _last_start, last_end = STANDARD_TEACHING_PERIODS[-1]
    lesson_minutes = 45
    break_minutes = 5
    extra_offset = period_number - last_period - 1
    start_minutes = _minutes(last_end) + break_minutes + (extra_offset * (lesson_minutes + break_minutes))
    return _clock_from_minutes(start_minutes), _clock_from_minutes(start_minutes + lesson_minutes)


def period_time_range(period: int) -> str:
    start, end = period_range(period)
    return f"{start.strftime('%H:%M')}-{end.strftime('%H:%M')}"


def spaced_period_time_range(period: int) -> str:
    start, end = period_range(period)
    return f"{start.strftime('%H:%M')} - {end.strftime('%H:%M')}"


def compact_period_label(period: int) -> str:
    return f"{int(period)}η\n{period_time_range(period)}"


def inline_period_label(period: int) -> str:
    return f"{int(period)}η ώρα ({period_time_range(period)})"


def export_period_label(period: int) -> str:
    return f"{int(period)}η ({period_time_range(period)})"


def period_windows(
    day: date,
    periods: list[int],
) -> list[tuple[int, datetime, datetime]]:
    windows = []
    for period in periods:
        start, end = period_range(period)
        windows.append((period, datetime.combine(day, start), datetime.combine(day, end)))
    return windows
