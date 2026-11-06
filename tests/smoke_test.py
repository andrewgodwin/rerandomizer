#!/usr/bin/env python3
"""Headless smoke test: run with `uv run python tests/smoke_test.py`.

Exercises settings validation, start/stop, control calls, and countdown
status using Textual's test harness with the backend stubbed out.
"""

import asyncio
import random

from rerandomizer import app as rerandomizer_app

calls: list[bool] = []
rerandomizer_app.control_player = lambda pause=True: calls.append(pause)
rerandomizer_app.BACKEND = "restim"


async def main() -> None:
    random.seed(42)
    app = rerandomizer_app.RandomizerApp()
    async with app.run_test() as pilot:
        # Edit a setting live
        app.query_one("#play_min").value = "0.2"
        await pilot.pause()
        assert app.play_range[0] == 0.2, app.play_range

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
        print("OK")


if __name__ == "__main__":
    asyncio.run(main())
