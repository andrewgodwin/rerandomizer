#!/usr/bin/env python3
"""Headless smoke test: run with `uv run python tests/smoke_test.py`.

Exercises settings validation, start/stop, control calls, and countdown
status using Textual's test harness with the backend stubbed out.
"""

import asyncio
import json
import random
import tempfile
from pathlib import Path

from rerandomizer import app as rerandomizer_app

calls: list[bool] = []
rerandomizer_app.control_player = (
    lambda pause=True, frequency=None: calls.append(pause)
)
rerandomizer_app.BACKEND = "restim"
settings_path = Path(tempfile.mkdtemp()) / "rerandomizer" / "settings.json"
rerandomizer_app.SETTINGS_PATH = settings_path


async def main() -> None:
    random.seed(42)
    app = rerandomizer_app.RandomizerApp()
    async with app.run_test(size=(80, 50)) as pilot:
        # Frequency defaults to 18-22Hz
        assert app.frequency_range == (18.0, 22.0), app.frequency_range

        # Edit a setting live
        app.query_one("#play_min").value = "0.2"
        await pilot.pause()
        assert app.play_range[0] == 0.2, app.play_range

        # Edit frequency live
        app.query_one("#frequency_max").value = "30"
        await pilot.pause()
        assert app.frequency_range == (18.0, 30.0), app.frequency_range

        # Invalid: frequency min > max keeps previous ranges
        app.query_one("#frequency_min").value = "40"
        await pilot.pause()
        assert app.frequency_range == (18.0, 30.0), app.frequency_range
        app.query_one("#frequency_min").value = "18"
        await pilot.pause()

        # Invalid: pause min > max keeps previous ranges
        app.query_one("#pause_min").value = "12"
        await pilot.pause()
        assert app.pause_range == (2.0, 9.0), app.pause_range

        # Start
        await pilot.click("#toggle")
        await asyncio.sleep(1.5)
        assert app._randomizing
        assert calls, "no control calls made"
        print("status:", app.query_one("#status").render())

        # Stop resumes playback
        await pilot.click("#toggle")
        await pilot.pause()
        assert not app._randomizing
        assert calls[-1] is False, "should resume playback on stop"
        print("control calls:", calls)

    # Valid settings were saved, and a fresh app picks them up
    saved = json.loads(settings_path.read_text())
    assert saved["play_range"] == [0.2, 8.0], saved
    assert saved["frequency_range"] == [18.0, 30.0], saved
    app2 = rerandomizer_app.RandomizerApp()
    async with app2.run_test(size=(80, 50)) as pilot:
        assert app2.play_range == (0.2, 8.0), app2.play_range
        assert app2.pause_range == (2.0, 9.0), app2.pause_range
        assert app2.frequency_range == (18.0, 30.0), app2.frequency_range
        assert app2.query_one("#play_min").value == "0.2"

    # Corrupt file falls back to defaults
    settings_path.write_text("not json")
    assert rerandomizer_app.load_settings() == {}
    print("OK")


if __name__ == "__main__":
    asyncio.run(main())
