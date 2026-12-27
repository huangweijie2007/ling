"""无需连接数据库或在线模型的请求契约测试。"""
import unittest

from pydantic import ValidationError

from fastapi_app.models import CoachIn, LoginIn, RegisterIn, TasksPutIn, TodoCreateIn, TodoUpdateIn
from fastapi_app.core.logic import clean_task, clean_todo_input, task_json


class RequestTests(unittest.TestCase):
    def test_auth_fields_hidden(self):
        for model in (LoginIn, RegisterIn):
            data = model(username="example", password="sample-sensitive-value")
            self.assertNotIn("sample-sensitive-value", repr(data))
            with self.assertRaises(ValidationError):
                model(username=["wrong"])

    def test_empty_task_list_must_be_explicit(self):
        for value in ({}, {"tasks": None}, {"tasks": [{"title": "  "}]},
                      {"tasks": [{"title": "测试"}] * 501}):
            with self.subTest(keys=value.keys()), self.assertRaises(ValidationError):
                TasksPutIn.model_validate(value)
        self.assertEqual(TasksPutIn(tasks=[]).tasks, [])

    def test_task_progress_presence(self):
        raw = {"tasks": [{"id": "1", "title": "阅读"},
                         {"id": "2", "title": "学习", "done": 0, "doneDates": [], "steps": []}]}
        self.assertEqual(TasksPutIn.model_validate(raw).model_dump(exclude_unset=True), raw)

    def test_task_first_step_and_duration_feedback_round_trip(self):
        raw = {
            "id": "task-1",
            "title": "英语听力",
            "firstStep": "打开课程并播放第 1 小节",
            "durationFeedback": {"minutes": 30, "rating": "right", "at": 1234567890},
        }
        body = TasksPutIn.model_validate({"tasks": [raw]}).model_dump(exclude_unset=True)
        cleaned = clean_task(body["tasks"][0])
        self.assertEqual(cleaned["first_step"], raw["firstStep"])
        self.assertEqual(cleaned["duration_feedback"], '{"minutes": 30, "rating": "right", "at": 1234567890}')

        row = {
            "id": "task-1",
            "title": "英语听力",
            "first_step": raw["firstStep"],
            "url": "",
            "days": 21,
            "minutes": 30,
            "unit": "day",
            "per_day": 1,
            "day_count": 0,
            "day_count_date": None,
            "mode": "countdown",
            "done": 0,
            "last_done_at": 0,
            "created_at": 123,
            "sort": 0,
            "start_date": None,
            "end_date": None,
            "done_dates": "",
            "repeat_rule": "",
            "steps": None,
            "duration_feedback": cleaned["duration_feedback"],
        }
        returned = task_json(row)
        self.assertEqual(returned["firstStep"], raw["firstStep"])
        self.assertEqual(returned["durationFeedback"], raw["durationFeedback"])

    def test_task_feedback_rating_is_allowlisted(self):
        cleaned = clean_task({
            "title": "阅读",
            "durationFeedback": {"minutes": 30, "rating": "unknown", "at": 123},
        })
        self.assertIsNone(cleaned["duration_feedback"])

    def test_todo_patch(self):
        self.assertEqual(TodoUpdateIn(done=True).model_dump(exclude_unset=True), {"done": True})
        self.assertEqual(TodoUpdateIn(date=None).model_dump(exclude_unset=True), {"date": None})
        with self.assertRaises(ValidationError):
            TodoCreateIn.model_validate({})
        for invalid in ({"subtasks": ["a"]}, {"done": "false"}, {"duration": True}):
            with self.assertRaises(ValidationError):
                TodoUpdateIn.model_validate(invalid)

    def test_todo_reschedule_date_round_trip(self):
        cleaned, error = clean_todo_input({"date": "2026-12-28"}, partial=True)
        self.assertIsNone(error)
        self.assertEqual(cleaned["due_date"], "2026-12-28")

    def test_media(self):
        for key in ("image", "video"):
            raw = {key: "media-payload"}
            body = CoachIn.model_validate(raw)
            self.assertEqual(body.model_dump(exclude_unset=True), raw)
            self.assertNotIn("media-payload", repr(body))
            with self.assertRaises(ValidationError):
                CoachIn.model_validate({key: {"data": ""}})
