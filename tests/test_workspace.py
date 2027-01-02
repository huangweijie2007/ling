import unittest

from fastapi_app.core.logic import settings_payload
from fastapi_app.workspace import DEFAULT_NAV


class WorkspaceTests(unittest.TestCase):
    def test_new_and_existing_accounts(self):
        new = settings_payload({"nav_order": DEFAULT_NAV})
        self.assertEqual(new["navOrder"][0], "today")
        old = settings_payload({"nav_order": "reading,study,todo,quit,hub,assistant", "nav_hidden": "exercise"})
        self.assertEqual(old["navOrder"][0], "reading")
        self.assertEqual(old["navOrder"][-1], "today")
        self.assertEqual(old["navHidden"], ["exercise"])
        self.assertNotIn("exercise", old["navOrder"])

    def test_can_hide_today_and_keep_custom_order(self):
        edited = settings_payload({"nav_order": "exercise,study,reading,todo,quit,hub,assistant",
                                   "nav_hidden": "today"})
        self.assertNotIn("today", edited["navOrder"])
        self.assertEqual(edited["navOrder"][0], "exercise")
