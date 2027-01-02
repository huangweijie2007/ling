import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch

from fastapi_app.core.logic import tool_review_stats
from fastapi_app.core.progress import activity_days, planned_dates, version
from fastapi_app.features import plan_items, plan_span, schedule_plan


class ProgressTests(unittest.TestCase):
    start = date(2026, 12, 28)

    def test_weekly_plan_uses_real_dates(self):
        mon = self.start
        task = dict(id="a", section="study", title="英语", repeat_rule="weekly:1,3,5",
                    start_date=mon, done_dates="2026-12-28,2026-12-30", days=3, done=2)
        cur = Mock()
        cur.fetchall.side_effect = [[task], [], [task], [dict(task_id="a", day=date(2027, 1, 1))]]
        with patch("fastapi_app.core.logic.date", wraps=date) as clock:
            clock.today.return_value = date(2027, 1, 2)
            self.assertEqual(tool_review_stats(cur, 1)["totals"],
                             dict(done=2, expected=3, rate=67, activeDays=2))
            self.assertEqual(tool_review_stats(cur, 1)["totals"]["rate"], 100)

    def test_quota_accounts_for_other_days_in_week(self):
        mon = self.start
        task = dict(start_date=mon, repeat_rule="weekquota:2", done_dates="2026-12-28,2026-12-30")
        self.assertEqual(list(planned_dates(task, mon, mon + timedelta(days=6))), [mon, mon + timedelta(days=2)])
        self.assertFalse(list(planned_dates(task, mon + timedelta(days=3), mon + timedelta(days=6))))

    def test_same_day_single_active_flag(self):
        rows = [dict(day=self.start, section=section, minutes=n) for section, n in
                [("study", 2), ("exercise", 9), ("study", 25)]]
        day = activity_days(rows)[self.start.isoformat()]
        self.assertEqual((day["study"], day["minutes"], day["exerciseMinutes"]), (1, 27, 9))

    def test_import_honors_quota_mode_and_repeat(self):
        item = plan_items([dict(title="练字", days=3, section="study", perDay=2,
                                minutes=30, repeatRule="every:2")])[0]
        self.assertEqual(plan_span(item, self.start), [self.start + timedelta(days=d) for d in (0, 2, 4)])
        cur = Mock()
        cur.fetchall.return_value = []
        with self.assertRaises(ValueError):
            schedule_plan(1, [item], 50, cur)
        untimed = plan_items([dict(item, mode="none")])[0]
        self.assertEqual(untimed["minutes"], 0)
        planned = schedule_plan(1, [untimed, untimed], 30, cur)
        self.assertEqual([x["duplicate"] for x in planned], [False, True])

    def test_versions_are_content_sensitive(self):
        self.assertEqual(version(dict(title="跑步", done=1)), version(dict(done=1, title="跑步")))
        self.assertNotEqual(version(dict(done=1)), version(dict(done=2)))
