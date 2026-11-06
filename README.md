# rerandomizer

A Textual TUI that randomly toggles media playback: play for a random
duration, pause for a random duration, forever. Instead of predefined
patterns, the play and pause durations are drawn uniformly from min/max
ranges you can edit live in the UI while it runs.

Successor to the `randomizer.py` script in flipscripter.

## Install

```sh
uv sync
```

Optionally expose the command globally:

```sh
uv tool install --path . rerandomizer
```

## Run

```sh
uv run rerandomizer            # restim backend (default)
uv run rerandomizer --vlc      # VLC HTTP API
uv run rerandomizer --foobar   # foobar2000 HTTP API
```

## Usage

- Set the play and pause min/max ranges (seconds) in the sidebar.
- Press **Start** (or `Ctrl+S`) to begin; settings can be changed live.
- The status bar shows a countdown; the log panel records every switch,
  settings change, and backend error.
- **Stop** (or quitting) resumes playback instead of leaving it paused.

## Backends

| Flag       | Backend                                   |
| ---------- | ----------------------------------------- |
| *(none)*   | restim via TCP (`localhost:12347`)        |
| `--restim` | restim via TCP (same as default)          |
| `--vlc`    | VLC via `http://127.0.0.1:8080`           |
| `--foobar` | foobar2000 via `http://localhost:8880`    |

## Keys

| Key      | Action     |
| -------- | ---------- |
| `Ctrl+S` | Start/Stop |
| `Ctrl+Q` | Quit       |
