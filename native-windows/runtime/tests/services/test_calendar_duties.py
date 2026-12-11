"""Synthetic lessons/duties roundtrip, privacy, civil ranges, DST and UID regression."""
from datetime import date, datetime, timedelta, timezone
from io import StringIO
import unittest

from dateutil.rrule import rrulestr
from dateutil.tz import tzical
from src.services.calendar_export import build_ics_calendar
from src.services.calendar_ics import export_calendar
from src.services.calendar_ics_format import ATHENS
from calendar_ics_fixture import parse_calendar, sample


class CalendarDutiesTests(unittest.TestCase):
    def export(self, data=None, scope="teacher", target_id="T_MAIN", start=date(2026, 10, 19), end=date(2026, 10, 26), include=True):
        return export_calendar(data or sample(), scope=scope, target_id=target_id,
                               date_from=start, date_to=end, include_duties=include,
                               generated_at=datetime(2026, 10, 1, tzinfo=timezone.utc))

    def test_personal_roundtrip_merges_groups_and_contains_only_own_lessons_and_duties(self):
        data = sample()
        before = data.model_dump_json()
        result = self.export(data)
        events = parse_calendar(result.text)
        self.assertEqual((result.lesson_count, result.duty_count, result.event_count), (4, 3, 7))
        lessons = [event for event in events if event["CATEGORIES"] == "LESSON"]
        duties = [event for event in events if event["CATEGORIES"] == "DUTY"]
        self.assertEqual(len(lessons), 4)
        self.assertEqual(len(duties), 3)
        monday = next(event for event in lessons if event["DTSTART"].astimezone(ATHENS).weekday() == 0)
        self.assertEqual(monday["SUMMARY"], "Μαθηματικά — Α1 / Γαλλικά Α1 / Α2")
        self.assertEqual(monday["LOCATION"], data.rooms[0].name)
        self.assertTrue(all(event["DTSTART"] < event["DTEND"] for event in events))
        unfolded = " ".join(str(value) for event in events for value in event.values())
        self.assertNotIn(data.teachers[1].name, unfolded)
        self.assertNotIn(data.teachers[2].name, unfolded)
        self.assertNotIn("T_OTHER", result.text)
        self.assertNotIn("ATTENDEE", result.text)
        self.assertNotIn("ORGANIZER", result.text)
        self.assertNotIn("METHOD:REQUEST", result.text)
        self.assertEqual(data.model_dump_json(), before)

    def test_school_calendar_includes_other_lessons_and_duties_without_mirror_duplicates(self):
        result = self.export(scope="all", target_id=None)
        events = parse_calendar(result.text)
        self.assertEqual((result.lesson_count, result.duty_count), (5, 4))
        descriptions = " ".join(event["DESCRIPTION"] for event in events)
        self.assertIn(sample().teachers[1].name, descriptions)
        self.assertIn(sample().teachers[2].name, descriptions)
        self.assertEqual(len([event for event in events if event["CATEGORIES"] == "LESSON" and event["DTSTART"] == datetime(2026, 10, 20, 7, 55, tzinfo=timezone.utc)]), 1)

    def test_coteacher_owns_lessons_but_no_duties_or_other_teacher_names(self):
        result = self.export(target_id="T_CO")
        self.assertEqual((result.lesson_count, result.duty_count), (3, 0))
        events = parse_calendar(result.text)
        self.assertNotIn(sample().teachers[0].name, " ".join(event["DESCRIPTION"] for event in events))
        self.assertTrue(result.warnings)

    def test_full_and_split_shift_hours_match_school_period_boundaries(self):
        result = self.export(scope="all", target_id=None)
        events = [event for event in parse_calendar(result.text) if event["CATEGORIES"] == "DUTY"]
        expected = {"Όλη η ημέρα": ("08:15", "14:10"), "1η βάρδια": ("08:15", "10:45"), "2η βάρδια": ("10:55", "14:10")}
        for event in events:
            shift = next(label for label in expected if label in event["SUMMARY"])
            clocks = tuple(event[key].astimezone(ATHENS).strftime("%H:%M") for key in ("DTSTART", "DTEND"))
            self.assertEqual(clocks, expected[shift])
            self.assertTrue(event["LOCATION"])

    def test_both_dst_transitions_preserve_exact_athens_lesson_and_duty_clocks(self):
        for start, end, hours in [(date(2026, 10, 19), date(2026, 10, 26), (5, 6)),
                                  (date(2026, 3, 23), date(2026, 3, 30), (6, 5))]:
            events = parse_calendar(self.export(start=start, end=end).text)
            for category in ["LESSON", "DUTY"]:
                monday = sorted([event for event in events if event["CATEGORIES"] == category and event["DTSTART"].astimezone(ATHENS).weekday() == 0], key=lambda event: event["DTSTART"])
                self.assertEqual(tuple(event["DTSTART"].hour for event in monday), hours)
                self.assertTrue(all(event["DTSTART"].astimezone(ATHENS).strftime("%H:%M") == "08:15" for event in monday))

    def test_inclusive_date_range_single_day_and_no_out_of_range_events(self):
        result = self.export(start=date(2026, 10, 20), end=date(2026, 10, 20))
        self.assertEqual((result.lesson_count, result.duty_count), (1, 1))
        events = parse_calendar(result.text)
        self.assertTrue(all(event["DTSTART"].astimezone(ATHENS).date() == date(2026, 10, 20) for event in events))
        self.assertNotIn("RRULE", result.text)
        result = self.export(start=date(2026, 10, 21), end=date(2026, 10, 22))
        self.assertEqual(result.event_count, 0)
        self.assertEqual(parse_calendar(result.text), [])

    def test_uid_stability_repeated_overlapping_ranges_renames_and_row_order(self):
        data = sample()
        first = parse_calendar(self.export(data).text)
        repeat = parse_calendar(self.export(data).text)
        self.assertEqual(first, repeat)
        expanded = parse_calendar(self.export(data, start=date(2026, 10, 12), end=date(2026, 11, 2)).text)
        self.assertTrue({event["UID"] for event in first}.issubset({event["UID"] for event in expanded}))
        data.teachers[0].name = "Μετονομασία"
        data.subjects[0].name = "Νέο όνομα"
        data.rooms[0].name = "Νέα αίθουσα"
        data.duty_posts[0].name = "Νέο πόστο"
        data.base_schedule.scheduled_assignments.reverse()
        data.duty_assignments.reverse()
        renamed = parse_calendar(self.export(data).text)
        self.assertEqual({event["UID"] for event in first}, {event["UID"] for event in renamed})
        self.assertTrue(all(event["UID"].startswith(event["CATEGORIES"].lower() + "-") for event in first))
        self.assertEqual(len(first), len({event["UID"] for event in first}))

    def test_escaping_folding_multibyte_text_newlines_and_injection_roundtrip(self):
        data = sample()
        data.subjects[0].name = "Μάθημα Ελληνικών 😀 " * 20 + "\\; ,\r\nEND:VEVENT\rBEGIN:VEVENT\nτέλος"
        data.duty_posts[0].name = "Αυλή 😀 " * 20 + "\\; ,\r\nLOCATION:Έγχυση"
        result = self.export(data)
        events = parse_calendar(result.text)
        self.assertEqual(len(events), result.event_count)
        self.assertTrue(any(data.subjects[0].name.replace("\r\n", "\n").replace("\r", "\n") in event["SUMMARY"] for event in events))
        self.assertTrue(any(event.get("LOCATION") == data.duty_posts[0].name.replace("\r\n", "\n") for event in events))
        self.assertTrue(all(event["DTSTAMP"].utcoffset() == timedelta(0) for event in events))

    def test_missing_empty_or_stale_duty_roster_gracefully_exports_lessons(self):
        data = sample()
        for assignments in [[], [data.duty_assignments[-1]], [data.duty_assignments[0].model_copy(update={"post_id": "MISSING"})],
                            [data.duty_assignments[0].model_copy(update={"segment": "invalid"})],
                            [data.duty_assignments[0].model_copy(update={"slot_index": 99})]]:
            data.duty_assignments = assignments
            result = self.export(data)
            self.assertEqual((result.lesson_count, result.duty_count), (4, 0))
            self.assertTrue(result.warnings)
            parse_calendar(result.text)

    def test_split_clamp_and_one_period_frame_do_not_create_invalid_shifts(self):
        data = sample()
        data.duty_posts[1].split_after_period = 11
        result = self.export(data)
        first = next(event for event in parse_calendar(result.text) if event["CATEGORIES"] == "DUTY" and "1η βάρδια" in event["SUMMARY"])
        self.assertEqual(first["DTEND"].astimezone(ATHENS).strftime("%H:%M"), "13:25")
        data.schedule_frame.periods_per_day = 1
        data.duty_posts[0].split_enabled = True
        result = self.export(data)
        full = [event for event in parse_calendar(result.text) if event["CATEGORIES"] == "DUTY"]
        self.assertEqual(len(full), 2)
        self.assertTrue(all(event["DTEND"].astimezone(ATHENS).strftime("%H:%M") == "09:00" for event in full))
        self.assertTrue(result.warnings)

    def test_lesson_only_api_keeps_scopes_weekly_recurrence_and_no_duties(self):
        data = sample()
        for scope, target, count in [("all", None, 4), ("teacher", "T_MAIN", 3), ("section", "A", 3), ("teacher", "MISSING", 0)]:
            text, actual = build_ics_calendar(data, scope=scope, target_id=target, anchor_day=date(2026, 10, 19))
            self.assertEqual(actual, count)
            events = parse_calendar(text)
            self.assertTrue(all(event["CATEGORIES"] == "LESSON" for event in events))
            self.assertTrue(all(event["DTSTART_PARAMS"] == ["TZID=Europe/Athens"] for event in events))
            zone = tzical(StringIO(text)).get("Europe/Athens")
            for event in events:
                start = datetime.strptime(event["DTSTART"], "%Y%m%dT%H%M%S").replace(tzinfo=zone)
                dates = list(rrulestr(event["RRULE"], dtstart=start)[:2])
                self.assertEqual(dates[0].hour, dates[1].hour)
                self.assertEqual(dates[0].utcoffset(), timedelta(hours=3))
                self.assertEqual(dates[1].utcoffset(), timedelta(hours=2))

    def test_invalid_options_reject_before_serializing(self):
        for options in [{"scope": "room"}, {"scope": "teacher"}, {"include_duties": "false"},
                        {"include_duties": True}, {"date_from": date(2026, 10, 19)},
                        {"date_from": date(2026, 10, 20), "date_to": date(2026, 10, 19)},
                        {"scope": "section", "target_id": "A", "include_duties": True,
                         "date_from": date(2026, 10, 19), "date_to": date(2026, 10, 20)}]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                export_calendar(sample(), **options)

    def test_duplicate_duties_and_identifiers_that_old_sanitization_collided_remain_distinct(self):
        data = sample()
        original = data.duty_assignments[0]
        data.duty_assignments.append(original.model_copy(deep=True))
        for post_id in ["A/B", "A?B", "Α/Β", "Α?Β"]:
            data.duty_posts.append(data.duty_posts[0].model_copy(update={"id": post_id}))
            data.duty_assignments.append(original.model_copy(update={"post_id": post_id}))
        result = self.export(data)
        duties = [event for event in parse_calendar(result.text) if event["CATEGORIES"] == "DUTY"]
        self.assertEqual(len(duties), 11)
        self.assertEqual(len(duties), len({event["UID"] for event in duties}))
        self.assertTrue(all(len(event["UID"].split("-")[1].split("@")[0]) == 64 for event in duties))


if __name__ == "__main__":
    unittest.main()
