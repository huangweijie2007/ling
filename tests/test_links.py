import unittest
from datetime import date
from unittest.mock import Mock

from fastapi_app.links import check_in, Conflict, link_record


class LinkedRecordsTests(unittest.TestCase):
    def test_exercise_checkin_per_task_quota(self):
        cur = Mock()
        cur.fetchone.return_value = None
        now = date(2027,1,2)
        t = dict(id="ex", done=0, days=3, unit="day", per_day=2, start_date=now,
                 day_count=0, day_count_date=None, repeat_rule="")
        one = check_in(cur,1,t,now)
        self.assertEqual((one["day_count"], one["done"]), (1,0))
        two = check_in(cur,1,one,now)
        self.assertEqual((two["day_count"], two["done"], two["done_dates"]), (2,1,now.isoformat()))
        with self.assertRaises(Conflict):
            check_in(cur,1,two,now)

    def test_wrong_account_link_is_rejected(self):
        cur = Mock()
        cur.fetchone.return_value = None
        with self.assertRaises(Conflict):
            link_record(cur,2,"book","key",{"taskId":"other"},{},None)
        self.assertEqual(cur.execute.call_args.args[1],(2,"other","reading"))
