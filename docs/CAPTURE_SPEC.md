# MultyCapture — Capture & Storage Specification

Version: 0.1 (draft)
Status: agreed baseline for the recorder

## 1. Concept

Every meaningful user action is recorded as an **event**. The atomic actions are:

- a **mouse click** (or scroll),
- a **keystroke** (consolidated into typed text where sensible).

Each event carries a **screenshot** plus the **context** in which it happened
(mouse position, active application window, its size and position). Replaying the
ordered event stream reconstructs the full session — this is the base layer from
which a screencast and step-by-step documentation are generated.

Nothing above this layer (screencast, Markdown/HTML docs) stores original data;
they are all *projections* of the event stream.

## 2. What triggers a capture

| Trigger                                   | Event type | Screenshot taken |
|-------------------------------------------|------------|------------------|
| Mouse button down                         | `click`    | yes (before UI reacts) |
| Mouse scroll (settled)                    | `scroll`   | yes |
| End of a typing burst                     | `type`     | yes (after burst) |
| Special key / shortcut (Enter, Tab, Ctrl+S…) | `key`   | yes |

**Screenshot timing:** captured on mouse **down**, so the shot shows the target the
user is about to act on (cursor position is stored so a highlight can be drawn
later). The *result* of the action is captured by the next event's screenshot.

**Keyboard — smart consolidation:** consecutive printable characters are buffered
into a single `type` event (`detail.text`). The buffer is flushed — producing the
event and one screenshot — when any of these occur:
- a non-character event happens (click, scroll, special key), or
- the typing goes idle for `typing_idle_flush_ms` (default 800 ms).

Modifier combos and non-printable keys (Enter, Tab, Esc, arrows, Ctrl+S, …) are
recorded as discrete `key` events and are never merged into a `type` buffer.

## 3. What each screenshot captures

**Scope = active monitor.** The full image of the monitor where the action
occurred is stored, and the active window's rect is recorded alongside it. This
lets later stages crop to the window, zoom to the cursor, or show the full monitor
without re-capturing. Format: PNG (lossless), one file per event.

## 4. Platform abstraction & context acquisition

MultyCapture targets **Windows and Linux**. The recorder never calls an OS API
directly; it talks to a `PlatformBackend` interface, and a factory selects the
concrete backend at runtime. This keeps all OS-specific code in one place and
makes the recorder identical across platforms.

The backend provides three capabilities:

1. `set_high_dpi_awareness()` — make coordinates/screenshots consistent on scaled displays.
2. `enumerate_monitors()` → list of `MonitorInfo` (geometry, primary flag, scale).
3. `get_active_window()` → `WindowInfo` (title, process, pid, rect) or `None`.

Screenshots and global input hooks are handled by cross-platform libraries
(`mss` and `pynput`) shared across backends; only the three capabilities above are
per-OS.

### 4.1 Windows backend
- `GetForegroundWindow()` → HWND
- `GetWindowText(hwnd)` → title
- `DwmGetWindowAttribute(DWMWA_EXTENDED_FRAME_BOUNDS)` (fallback `GetWindowRect`) → rect
- `GetWindowThreadProcessId(hwnd)` → PID → process image name (e.g. `Code.exe`)
- `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)` at startup
- Deps: `pywin32` (or pure `ctypes`)

### 4.2 Linux backend (X11)
- Active window via EWMH: `_NET_ACTIVE_WINDOW`
- Title via `_NET_WM_NAME` / `WM_NAME`
- Geometry via `get_geometry()` + translate-to-root for absolute rect
- PID via `_NET_WM_PID`; process name from `/proc/<pid>/comm`
- DPI/scale: read from X resources / RandR; X11 is typically unscaled (scale 1.0)
- Deps: `python-xlib`, `ewmh`

### 4.3 Wayland
Not supported for capture. Wayland blocks global input hooks and cross-window
geometry reads by design. On startup the Linux factory detects the session type
(`XDG_SESSION_TYPE` / `WAYLAND_DISPLAY`); under Wayland it raises a clear,
actionable error asking the user to log into an **Xorg/X11** session. A future
Wayland backend could use `xdg-desktop-portal` (with per-capture user consent) but
is out of scope for v0.1.

### 4.4 Coordinate conventions
Monitor index is resolved from the cursor position against the enumerated
monitors. All coordinates are **physical pixels** of the virtual desktop;
consumers must not assume any particular DPI.

## 5. Storage layout

```
captures/
  session_<YYYYMMDD_HHMMSS>/
    session.json        # session metadata (screen config, OS, settings)
    events.jsonl        # append-only, one JSON object per line
    shots/
      000001.png
      000002.png
      ...
    finish.json         # only with a finish action, written when it is started (§10)
```

`events.jsonl` is **JSON Lines**: each event is appended as a single line once
its screenshot is saved, in recording order, by a writer thread that runs a
fraction of a second behind the input. This is crash-safe (a kill mid-session
loses only the events still queued, normally the last one), streamable, and
diff-friendly. Screenshots are referenced by
relative path and never inlined.

One exception to append-only: the **most recent** line may be taken back, along
with its screenshot, and its sequence number released for the next event. This
is how the click that operates MultyCapture's own tray leaves no trace — it is
attributed to the user's application, because clicking a panel does not change
the active window, so it cannot be recognised until the tray reacts a moment
later. Only the last line, only before the next event is written, and always on
a line boundary: a reader never sees a partial record.

## 6. session.json

```jsonc
{
  "id": "session_20260811_143022",
  "created_at": "2026-08-11T14:30:22.123456",  // ISO-8601, local
  "os": "Windows-11-10.0.22000",                // platform.platform(); Linux e.g. "Linux-6.8.0-x11"
  "platform": "windows",                         // windows | linux  (backend family)
  "app_version": "0.1.0",
  "monitors": [
    { "index": 0, "x": 0, "y": 0, "width": 2560, "height": 1440,
      "primary": true, "scale": 1.5 }
  ],
  "capture_config": {
    "shot_scope": "monitor",          // monitor | window | virtual_desktop
    "image_format": "png",
    "keyboard_mode": "consolidate",   // consolidate | every_key | shortcuts_only
    "typing_idle_flush_ms": 800,
    "capture_on": "mouse_down",       // mouse_down | mouse_up
    "mode": "documentation"           // documentation | test  (absent before schema 0.2)
  },
  "ended_at": null,                    // filled on clean stop
  "event_count": 0                     // filled on clean stop
}
```

## 7. Event schema (events.jsonl)

Common envelope for every event:

```jsonc
{
  "seq": 42,                            // 1-based, monotonic within session
  "t": 3.482,                           // seconds since session start (monotonic clock)
  "ts": "2026-08-11T14:30:25.605",      // wall-clock ISO-8601
  "type": "click",                      // click | scroll | type | key
  "screenshot": "shots/000042.png",     // relative to session dir; null if capture failed

  "mouse":   { "x": 1204, "y": 806 },   // absolute, virtual-desktop pixels
  "monitor": 0,                         // monitor index the action occurred on

  "window": {                           // null if no foreground window resolvable
    "title":   "main.py — Visual Studio Code",
    "process": "Code.exe",
    "pid":     12345,
    "rect":    { "x": 100, "y": 50, "width": 1600, "height": 1200 }
  },

  "mouse_rel": {                        // relative to window; null if window is null
    "x": 1104, "y": 756,                // pixels from window top-left
    "nx": 0.69, "ny": 0.63             // normalized 0..1 within window (resolution-independent)
  },

  "detail": { /* type-specific, see below */ },

  "element": null                       // test mode, clicks only; see 7.1
}
```

### detail by type

```jsonc
// click
"detail": { "button": "left", "action": "down", "click_count": 1, "keys": ["ctrl"] }
// button: left | right | middle
// action: down | up
// click_count: 1 (single) | 2 (double)
// keys (schema 0.3): keys held down at the click. Modifiers first, always in the
//   order ctrl, alt, shift, win; then any other key in the order it went down,
//   named like key.key ("b", "space"). A key repeated by autorepeat appears once.
//   [] for a plain click; absent in older files, read as [].

// scroll
"detail": { "dx": 0, "dy": -3 }        // wheel deltas; negative dy = scroll down

// type  (consolidated printable characters)
"detail": { "text": "hello world" }

// key   (special / shortcut)
"detail": { "key": "s", "modifiers": ["ctrl"], "combo": "ctrl+s" }
// key: canonical key name (single char or name like "enter", "tab", "esc", "up")
// modifiers: subset of ["ctrl","alt","shift","win"] (ordered as listed)
// combo: normalized human-readable shortcut string
```

### 7.1 element (schema 0.2, test recordings)

In a recording made with `capture_config.mode = "test"`, every `click` event
carries the UI element under the pointer, as the platform's accessibility API
reported it at mouse-down, before the application reacted:

```jsonc
"element": {
  "source": "uia",                      // which API answered (Windows: UI Automation)
  "name": "Collegamenti",               // the control's accessible name; "" if it has none
  "automation_id": "AppEditLinksCmd",   // the application's id for it; "" if none
  "control_type": "Button",             // the API's own name for the kind of control
  "class_name": "Button",
  "framework": "Win32",                 // UI framework, when the API says
  "pid": 3056,                          // may differ from window.pid (hosted UI)
  "rect": { "x": 10, "y": 10, "width": 80, "height": 24 },
  "runtime_id": [42, 3056, 7],          // identity while the element exists; not a locator
  "ancestors": [                        // parent first, up to the top-level window; no desktop
    { "name": "Barra multifunzione", "automation_id": "Ribbon", "control_type": "Pane", "class_name": "" },
    { "name": "Autodesk Inventor Professional 2025", "automation_id": "", "control_type": "Window", "class_name": "Afx:..." }
  ],
  "ancestors_complete": true            // false: the walk was cut short (time budget, error)
}
```

`ancestors` is read in UIA's control view, starting at the same moment as the
element: a click often closes the window it lands in, and afterwards the chain
can no longer be read. The walk in the input hook stops starting calls after
50 ms and carries on, before the line is written, for up to one more second.
A chain that still did not reach the top-level window (time, an error, the
window gone by then) has `ancestors_complete: false`, as does an element
written without the key. The ancestor values in the example are illustrative, not captured.

`element` is `null` on every other event type, in documentation recordings,
on platforms without a lookup (Linux, for now), and whenever the lookup failed
or timed out — the click itself is always recorded. Fields are what the API
said, unedited. A reader of schema 0.1 files sees no `element` key at all.

## 8. Invariants

- `seq` is strictly increasing with no gaps; `shots/NNNNNN.png` matches `seq`.
- Every event line is independently valid JSON (no trailing commas, one per line).
- Coordinates are physical pixels; consumers must not assume 96 DPI.
- A missing screenshot sets `screenshot: null` but the event is still recorded.
- Privacy note: `type.text` may contain sensitive input (passwords). A future
  redaction pass may mask events whose target window/field is flagged; the raw
  recorder does **not** filter by default. (Tracked for later.)

## 9. Out of scope for this layer

Screencast rendering, step de-duplication, annotation, and doc generation all read
this event stream and are specified separately. This document governs only how raw
capture data is produced and stored.

## 10. The finish action (finish.json)

With `--on-finish PROGRAM` (tray, `mc tray`, `mc record`, `mc report`), MultyCapture writes
`finish.json` into the session folder once the recording is over and starts
`PROGRAM` with the file's path as its only argument (`argv[1]`). The tray does
it after the automatic document, whether that succeeded or not; at once when no
document is built (switched off, cancelled, or an empty recording). It is
started detached: MultyCapture does not wait for it, and a program that cannot
be started is reported to the user, never retried.

```jsonc
{
  "manifest_version": 1,                 // raised only when a field changes meaning or goes
  "app": "MultyCapture",
  "app_version": "2026.1.1",
  "finished_at": "2026-12-05T15:02:11.481002",   // ISO-8601, local
  "session_dir": "/home/u/.local/share/MultyCapture/captures/session_20261205_150102",
  "session_json": ".../session_20261205_150102/session.json",
  "events_jsonl": ".../session_20261205_150102/events.jsonl",
  "shots_dir": ".../session_20261205_150102/shots",
  "event_count": 12,                     // may be 0: the program decides what to do then
  "document": "/home/u/Documents/MultyCapture/session_20261205_150102.docx",  // or null
  "log": "/home/u/.local/share/MultyCapture/logs/multycapture.log",
  "context": { },                         // the --context object, as given; {} without one
  "description": ""                       // what the user wrote about the problem (mc report); "" otherwise
}
```

- Every path is absolute.
- `document` is `null` when no document was built or building it failed.
- `context` is never read by MultyCapture. Whoever starts it puts there what the
  program needs (product, version, the error being reported); a `--context`
  file that is not a JSON object stops MultyCapture before it records anything.
- A new field may appear without `manifest_version` changing: a program must
  ignore the fields it does not know.
