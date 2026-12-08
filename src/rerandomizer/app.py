#!/usr/bin/env python3
"""Randomizer TUI — random play/pause toggling for media players.

A single-file Textual TUI. Instead of predefined patterns, play and pause
durations — and the pulse frequency for each play phase — are drawn
uniformly from configurable min/max ranges that can be edited live while
the randomizer is running. Frequency is sent to restim as its P0 axis
(e.g. ``P00020`` for 20Hz); other backends ignore it.

Backend selection (CLI flags):
    --vlc       control VLC via its HTTP API
    --foobar    control foobar2000 via its HTTP API
    --restim    control restim via TCP (default, flag optional)

Example:
    rerandomizer            # restim (default)
    rerandomizer --vlc
"""

import json
import os
import random
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    RichLog,
    Static,
)

FOOBAR_API_BASE = "http://localhost:8880/api"
VLC_API_BASE = "http://127.0.0.1:8080/requests/status.xml?"
RESTIM_TCP_BASE = ("localhost", 12347)

SETTINGS_PATH = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    / "rerandomizer"
    / "settings.json"
)
RANGE_KEYS = ("play_range", "pause_range", "frequency_range")


def load_settings() -> dict[str, tuple[float, float]]:
    """Return saved ranges from SETTINGS_PATH, skipping missing/invalid ones."""
    try:
        data = json.loads(SETTINGS_PATH.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    settings = {}
    for key in RANGE_KEYS:
        try:
            lo, hi = (float(v) for v in data[key])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 < lo <= hi:
            settings[key] = (lo, hi)
    return settings


def save_settings(settings: dict[str, tuple[float, float]]) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: list(v) for k, v in settings.items()}, indent=2))
    tmp.replace(SETTINGS_PATH)

if "--vlc" in sys.argv:
    BACKEND = "vlc"
elif "--foobar" in sys.argv:
    BACKEND = "foobar"
else:
    BACKEND = "restim"


def control_foobar(pause=True):
    with httpx.Client() as client:
        if pause:
            client.post(FOOBAR_API_BASE + "/player/pause", timeout=1)
        else:
            client.post(FOOBAR_API_BASE + "/player/play", timeout=1)


def control_vlc(pause=True):
    with httpx.Client(auth=httpx.BasicAuth(username="", password="password")) as client:
        paused = "<state>paused" in client.get(VLC_API_BASE).text
        if paused != pause:
            client.get(VLC_API_BASE + "command=pl_pause", timeout=1)


def control_restim(pause=True, frequency=None):
    with socket.create_connection(RESTIM_TCP_BASE, timeout=1) as s:
        if frequency is not None:
            s.sendall(f"P0{round(frequency):02d}00\n".encode())
        s.sendall(b"V00000\n" if pause else b"V09999\n")


def control_player(pause=True, frequency=None):
    if BACKEND == "vlc":
        control_vlc(pause)
    elif BACKEND == "foobar":
        control_foobar(pause)
    else:
        control_restim(pause, frequency)


class RandomizerApp(App):
    TITLE = "Randomizer"

    CSS = """
    #main {
        height: 1fr;
    }
    #sidebar {
        width: 34;
        padding: 1 2;
        overflow-y: auto;
    }
    #sidebar Label {
        margin-top: 1;
        text-style: bold;
    }
    #toggle {
        margin-top: 2;
        width: 100%;
    }
    #right {
        width: 1fr;
    }
    #status {
        height: 3;
        content-align: center middle;
        text-style: bold;
        background: $surface;
    }
    #log {
        height: 1fr;
        border: round $primary;
        padding: 0 1;
    }
    """

    BINDINGS = [
        ("ctrl+s", "toggle", "Start/Stop"),
        ("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self):
        super().__init__()
        # Last validated ranges, matching the original "Normal" pattern spans.
        self.play_range = (2.0, 8.0)
        self.pause_range = (2.0, 9.0)
        self.frequency_range = (18.0, 22.0)
        for key, value in load_settings().items():
            setattr(self, key, value)
        self._randomizing = False
        self._paused = False
        self._stop_event = threading.Event()
        self._thread = None
        self._last_error = None
        self._warned_invalid = False

    def compose(self) -> ComposeResult:
        self.sub_title = f"backend: {BACKEND}"
        yield Header()
        with Horizontal(id="main"):
            with Vertical(id="sidebar"):
                yield Label("Play duration (s)")
                yield Input(
                    str(self.play_range[0]),
                    type="number",
                    placeholder="play min",
                    id="play_min",
                )
                yield Input(
                    str(self.play_range[1]),
                    type="number",
                    placeholder="play max",
                    id="play_max",
                )
                yield Label("Pause duration (s)")
                yield Input(
                    str(self.pause_range[0]),
                    type="number",
                    placeholder="pause min",
                    id="pause_min",
                )
                yield Input(
                    str(self.pause_range[1]),
                    type="number",
                    placeholder="pause max",
                    id="pause_max",
                )
                yield Label("Frequency (Hz)")
                yield Input(
                    str(self.frequency_range[0]),
                    type="number",
                    placeholder="freq min",
                    id="frequency_min",
                )
                yield Input(
                    str(self.frequency_range[1]),
                    type="number",
                    placeholder="freq max",
                    id="frequency_max",
                )
                yield Button("Start", id="toggle", variant="success")
            with Vertical(id="right"):
                yield Static("Stopped", id="status")
                yield RichLog(id="log", highlight=True, markup=True)
        yield Footer()

    def on_mount(self) -> None:
        self._log(f"Backend: [bold]{BACKEND}[/bold]")
        self._log("Set min/max ranges, then press Start (Ctrl+S).")

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def on_input_changed(self, event: Input.Changed) -> None:
        self._refresh_settings()

    def _refresh_settings(self) -> None:
        """Read the six inputs; keep the last valid ranges."""
        inputs = {
            name: self.query_one(f"#{name}", Input)
            for name in (
                "play_min",
                "play_max",
                "pause_min",
                "pause_max",
                "frequency_min",
                "frequency_max",
            )
        }
        values = {}
        for name, widget in inputs.items():
            if not widget.is_valid or not widget.value:
                return  # incomplete/invalid input; keep previous settings
            try:
                values[name] = float(widget.value)
            except ValueError:
                return

        if any(v <= 0 for v in values.values()):
            self._warn_invalid("ranges must be positive")
            return
        if any(
            values[f"{axis}_min"] > values[f"{axis}_max"]
            for axis in ("play", "pause", "frequency")
        ):
            self._warn_invalid("min > max")
            return
        self._warned_invalid = False

        new_play = (values["play_min"], values["play_max"])
        new_pause = (values["pause_min"], values["pause_max"])
        new_frequency = (values["frequency_min"], values["frequency_max"])
        if (
            new_play != self.play_range
            or new_pause != self.pause_range
            or new_frequency != self.frequency_range
        ):
            self.play_range = new_play
            self.pause_range = new_pause
            self.frequency_range = new_frequency
            self._log(
                f"Settings: play {new_play[0]:g}-{new_play[1]:g}s, "
                f"pause {new_pause[0]:g}-{new_pause[1]:g}s, "
                f"frequency {new_frequency[0]:g}-{new_frequency[1]:g}Hz"
            )
            try:
                save_settings({key: getattr(self, key) for key in RANGE_KEYS})
            except OSError as e:
                self._log(f"[red]Could not save settings: {e}[/red]")

    def _warn_invalid(self, reason: str) -> None:
        if not self._warned_invalid:
            self._log(
                f"[yellow]Invalid ranges ({reason}); keeping previous settings.[/yellow]"
            )
            self._warned_invalid = True

    # ------------------------------------------------------------------
    # Start / stop
    # ------------------------------------------------------------------

    def action_toggle(self) -> None:
        button = self.query_one("#toggle", Button)
        if self._randomizing:
            self._stop_event.set()
            if self._thread is not None:
                self._thread.join(timeout=2)
            self._randomizing = False
            self._set_status("Stopped")
            button.label = "Start"
            button.variant = "success"
            control_player(pause=False)  # don't leave the player paused
            self._log("Stopped; playback resumed.")
        else:
            self._refresh_settings()
            self._stop_event.clear()
            self._last_error = None
            self._randomizing = True
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()
            button.label = "Stop"
            button.variant = "error"
            self._log("Started.")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "toggle":
            self.action_toggle()

    def on_unmount(self) -> None:
        if self._randomizing:
            self._stop_event.set()
            try:
                control_player(pause=False)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Worker loop (runs in a thread)
    # ------------------------------------------------------------------

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            play_time = random.uniform(*self.play_range)
            frequency = random.uniform(*self.frequency_range)
            self._log(f"Playing for {play_time:.1f}s at {frequency:.0f}Hz")
            self._paused = False
            self._control(pause=False, frequency=frequency)
            if not self._sleep_counting(play_time, f"Playing at {frequency:.0f}Hz"):
                break

            pause_time = random.uniform(*self.pause_range)
            self._log(f"Pausing for {pause_time:.1f}s")
            self._paused = True
            self._control(pause=True)
            if not self._sleep_counting(pause_time, "Paused"):
                break

    def _sleep_counting(self, total: float, label: str) -> bool:
        """Sleep in small steps, updating the countdown. False if stopped."""
        remaining = total
        while remaining > 0:
            if self._stop_event.is_set():
                return False
            time.sleep(min(0.1, remaining))
            remaining -= 0.1
            self.call_from_thread(
                self._set_status, f"{label} — {max(remaining, 0):.1f}s left"
            )
        return True

    def _control(self, pause: bool, frequency: float | None = None) -> None:
        try:
            control_player(pause=pause, frequency=frequency)
            self._last_error = None
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            if msg != self._last_error:
                self._log(f"[red]Control error: {msg}[/red]")
                self._last_error = msg

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------

    def _set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(text)

    def _log(self, text: str) -> None:
        log = self.query_one("#log", RichLog)
        if threading.current_thread() is threading.main_thread():
            log.write(text)
        else:
            self.call_from_thread(log.write, text)


def main() -> None:
    RandomizerApp().run()


if __name__ == "__main__":
    main()
