import unittest
from datetime import date
from unittest.mock import Mock, patch

from fastapi_app.core.experience import award_progress, experience_levels, level_progress


class ExperienceTests(unittest.TestCase):
    def test_thresholds_have_no_level_cap(self):
        for n in (0, 1, 2, 123, 10**11):
            start = 5 * n * (n + 3)
            need = 20 + 10 * n
            for earned in (0, need - 1):
                self.assertEqual(level_progress(start + earned), dict(
                    level=n + 1, current=earned, required=need, xp=start + earned))

    @patch("fastapi_app.core.experience.record_units")
    def test_daily_bonus_is_per_task_and_day(self, record):
        today = date(2026, 12, 30)
        tasks = [dict(id=k, days=2, done=1, unit="day", per_day=12,
                      day_count=12, day_count_date=today) for k in ("a", "b")]
        yesterday = dict(tasks[0], day_count_date=date(2026, 12, 29))
        previous = {"a": dict(tasks[0], done=0, day_count=11), "b": yesterday}
        for section in ("study", "exercise"):
            record.reset_mock()
            award_progress(None, 5, section, previous, tasks, today)
            self.assertEqual([c.args[3:] for c in record.call_args_list], [
                ("checkin", "a/2026-12-30", 11, 12), ("daily", "a/2026-12-30", 0, 1),
                ("checkin", "b/2026-12-30", 0, 12), ("daily", "b/2026-12-30", 0, 1)])
            record.reset_mock()
            award_progress(None, 5, section, {t["id"]: t for t in tasks}, tasks, today)
            record.assert_not_called()

    @patch("fastapi_app.core.experience.record_units")
    def test_book_requires_last_page(self, record):
        task = dict(id="book", done=9, days=10)
        award_progress(None, 5, "reading", {}, [task], date.today())
        record.assert_not_called()
        award_progress(None, 5, "reading", {"book": task}, [dict(task, done=10)], date.today())
        record.assert_called_once_with(None, 5, "reading", "book", "book", 0, 1)

    def test_shared_and_module_totals(self):
        cursor = Mock()
        cursor.fetchall.return_value = [
            dict(section="study", kind="checkin", units=12),
            dict(section="study", kind="daily", units=1),
            dict(section="reading", kind="book", units=2)]
        levels = experience_levels(cursor, 5)
        self.assertEqual([levels[k]["xp"] for k in ("study", "exercise", "reading", "total")],
                         [17, 0, 20, 24])
