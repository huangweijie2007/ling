"""无需连接数据库或在线模型的请求契约测试。"""
import unittest

from pydantic import ValidationError

from fastapi_app.models import CoachIn, LoginIn, RegisterIn, TasksPutIn, TodoCreateIn, TodoUpdateIn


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

    def test_todo_patch(self):
        self.assertEqual(TodoUpdateIn(done=True).model_dump(exclude_unset=True), {"done": True})
        self.assertEqual(TodoUpdateIn(date=None).model_dump(exclude_unset=True), {"date": None})
        with self.assertRaises(ValidationError):
            TodoCreateIn.model_validate({})
        for invalid in ({"subtasks": ["a"]}, {"done": "false"}, {"duration": True}):
            with self.assertRaises(ValidationError):
                TodoUpdateIn.model_validate(invalid)

    def test_media(self):
        for key in ("image", "video"):
            raw = {key: "media-payload"}
            body = CoachIn.model_validate(raw)
            self.assertEqual(body.model_dump(exclude_unset=True), raw)
            self.assertNotIn("media-payload", repr(body))
            with self.assertRaises(ValidationError):
                CoachIn.model_validate({key: {"data": ""}})
