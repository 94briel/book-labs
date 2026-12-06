import unittest
from unittest.mock import MagicMock, patch

import httpx
from fastapi import HTTPException

import control_plane

ROW = {
    "incident": "INC-0412", "status": "approved", "incident_status": "open",
    "action": {"action": "rollback", "service": "payments", "to_version": "2.0.0", "incident": "INC-0412"},
    "staging": {"passed": True, "release": "2.1.0"},
}


class ExecuteTest(unittest.TestCase):
    def execute(self, running: str | None, measured) -> dict:
        db, self.compose = MagicMock(), MagicMock()
        db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = ROW
        with patch.multiple(control_plane, db=db, audit=MagicMock(), compose=self.compose, wait=MagicMock(),
                            kill_switch_engaged=lambda: False, released_versions=lambda: {"2.0.0": {}},
                            running_version=lambda service: running, capture_error_rate=measured):
            return control_plane.execute("INC-0412")

    def test_an_approval_does_not_outlive_its_release(self):
        with self.assertRaises(HTTPException):
            self.execute("2.2.0", MagicMock(return_value=0.0))
        self.compose.assert_not_called()

    def test_a_stopped_service_can_be_rolled_back(self):
        result = self.execute(None, MagicMock(return_value=0.0))
        self.assertEqual(result["verdict"], "PASS")

    def test_a_check_that_cannot_measure_fails(self):
        result = self.execute("2.1.0", MagicMock(side_effect=httpx.ConnectError("no answer")))
        self.assertEqual(result["verdict"], "FAIL")
