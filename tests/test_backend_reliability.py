"""Backend failure semantics and account scoping without external services."""
import asyncio
import unittest

from starlette.requests import Request

from fastapi_app import main
from fastapi_app.core.logic import run_coach_tool, tool_list_tasks


class FakeCursor:
    def __init__(self, fail_verification=False, empty_verification=False):
        self.fail_verification = fail_verification
        self.empty_verification = empty_verification
        self.calls = []
        self.lastrowid = 1
        self.fetchone_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if self.fail_verification and "SELECT" in sql and "WHERE id = %s AND user_id = %s" in sql:
            raise RuntimeError("verification read failed")

    def fetchone(self):
        self.fetchone_calls += 1
        if self.empty_verification and self.fetchone_calls == 2:
            return None
        return {"s": None}

    def fetchall(self):
        return []


class FakeConnection:
    def __init__(self, fail_verification=False, empty_verification=False):
        self.cur = FakeCursor(fail_verification, empty_verification)
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return self.cur

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


class BackendReliabilityTests(unittest.TestCase):
    def test_tool_write_rolls_back_when_verification_read_fails(self):
        conn = FakeConnection(fail_verification=True)
        result, summary = run_coach_tool(
            conn, 73, "create_task", {"section": "study", "title": "Test task"}
        )
        self.assertFalse(result["ok"])
        self.assertEqual(summary, "执行出错")
        self.assertEqual(conn.commits, 0)
        self.assertEqual(conn.rollbacks, 1)

    def test_tool_write_rolls_back_when_verification_finds_no_row(self):
        conn = FakeConnection(empty_verification=True)
        result, _summary = run_coach_tool(
            conn, 73, "create_task", {"section": "study", "title": "Test task"}
        )
        self.assertFalse(result["ok"])
        self.assertEqual(conn.commits, 0)
        self.assertEqual(conn.rollbacks, 1)

    def test_task_tool_read_is_scoped_to_requesting_account(self):
        cur = FakeCursor()
        tool_list_tasks(cur, 73)
        sql, params = cur.calls[0]
        self.assertIn("WHERE user_id = %s", sql)
        self.assertEqual(params, (73,))

    def test_unexpected_api_errors_use_standard_json_envelope(self):
        request = Request({"type": "http", "method": "GET", "path": "/api/test",
                           "headers": [], "query_string": b"", "server": ("test", 80),
                           "scheme": "http", "http_version": "1.1"})
        response = asyncio.run(main._on_unexpected_error(request, RuntimeError("secret detail")))
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.body, b'{"error":"\\u8bf7\\u6c42\\u5931\\u8d25\\uff0c\\u8bf7\\u7a0d\\u540e\\u518d\\u8bd5"}\n')
        self.assertNotIn(b"secret detail", response.body)


if __name__ == "__main__":
    unittest.main()
