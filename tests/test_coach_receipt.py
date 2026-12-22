"""教练回复的创建回执检查。"""
import unittest

from fastapi_app.core.logic import checked_coach_text


class CoachReceiptTests(unittest.TestCase):
    def test_unconfirmed_creation(self):
        for tools in ([], [{"name": "list_tasks", "ok": True}],
                      [{"name": "create_task", "ok": False}]):
            text = checked_coach_text("已根据计划创建学习任务：高数", tools)
            self.assertIn("没有收到", text)

    def test_confirmed_creation(self):
        result = [{"name": "create_task", "ok": True}]
        self.assertEqual(checked_coach_text("任务已创建", result), "任务已创建")

    def test_no_claim(self):
        for text in ("未创建任务", "你已经有一条学习任务", "先查重再创建任务", "如何查看已创建的任务？"):
            self.assertEqual(checked_coach_text(text, []), text)
