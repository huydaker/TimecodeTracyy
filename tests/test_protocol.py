from __future__ import annotations

import unittest

from app.models import ClockAnchor
from app.protocol import ProtocolError, parse_master_message


class ProtocolTests(unittest.TestCase):
    def test_clock_anchor_parses(self) -> None:
        result = parse_master_message(
            {
                "type": "clock_anchor",
                "sequence": 10,
                "run_id": "SHOW-001",
                "absolute_frame": 90000,
                "source_unix_ms": 1785934800000,
                "running": True,
                "state": "RUNNING",
            }
        )
        self.assertIsInstance(result, ClockAnchor)

    def test_unknown_message_is_rejected(self) -> None:
        with self.assertRaises(ProtocolError):
            parse_master_message({"type": "fire", "sequence": 1})


if __name__ == "__main__":
    unittest.main()
