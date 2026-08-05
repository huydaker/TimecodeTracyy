from __future__ import annotations

import unittest

from app.models import PrepareRun, StartRun


class ModelTests(unittest.TestCase):
    def test_prepare_run_accepts_25_fps(self) -> None:
        message = PrepareRun.model_validate(
            {
                "type": "prepare_run",
                "sequence": 1,
                "run_id": "SHOW-001",
                "fps": "25",
                "drop_frame": False,
                "music_offset_frames": 90000,
                "preroll_frames": 1500,
                "duration_frames": 112500,
                "required_nodes": ["NODE-01"],
            }
        )
        self.assertEqual(message.music_offset_frames, 90000)

    def test_drop_frame_rejects_wrong_fps(self) -> None:
        with self.assertRaises(ValueError):
            PrepareRun.model_validate(
                {
                    "type": "prepare_run",
                    "sequence": 1,
                    "run_id": "SHOW-001",
                    "fps": "25",
                    "drop_frame": True,
                    "music_offset_frames": 90000,
                    "preroll_frames": 1500,
                    "duration_frames": 112500,
                }
            )

    def test_start_expiry_must_follow_t0(self) -> None:
        with self.assertRaises(ValueError):
            StartRun.model_validate(
                {
                    "type": "start_run",
                    "sequence": 3,
                    "run_id": "SHOW-001",
                    "music_t0_unix_ms": 2000,
                    "expires_at_unix_ms": 1000,
                }
            )


if __name__ == "__main__":
    unittest.main()
