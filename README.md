# Franz-AI

A stateless, turn-based desktop automation agent powered by Vision Language Models.
Zero pip dependencies. Pure Python 3.13 stdlib + Win32 API. Pluggable brain system.

```
franz-ai/
├── franz.py .............. entry point, action/overlay queues, brain loader
├── router.py ............. VLM communication, turn orchestration, HTTP server
├── win32.py .............. Windows 11 native input (mouse, keyboard, screenshots)
├── panel.html ............ Chrome overlay panel (Canvas annotation renderer)
├── brain_generic.py ...... general-purpose desktop explorer (two-stage VLM)
├── brain_chess.py ........ chess.com player (single-stage, drag-only)
├── brain_paint_cat.py .... MS Paint cat artist (single-stage, drag-only)
├── brain_narrative.py .... self-aware narrative entity (single-stage, raw passthrough)
└── brain_qwen3-vl-2b_computer_use.py  full computer control agent (two-stage VLM)
```

---

## System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                          FRANZ CORE LOOP                            │
│                                                                     │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐    ┌──────────────┐  │
│  │ CAPTURE  │───>│ ANNOTATE │───>│ VLM CALL │───>│ BRAIN PARSE  │  │
│  │ screen   │    │ overlays │    │ /chat/   │    │ on_vlm_      │  │
│  │ (win32)  │    │ (panel)  │    │ complet. │    │ response()   │  │
│  └──────────┘    └──────────┘    └──────────┘    └──────┬───────┘  │
│       ^                                                  │          │
│       │          ┌──────────┐    ┌──────────┐           │          │
│       └──────────│ EXECUTE  │<───│ ACTION   │<──────────┘          │
│                  │ actions  │    │ QUEUE    │                       │
│                  │ (win32)  │    │ + OVERLAY│                       │
│                  └──────────┘    │ QUEUE    │                       │
│                                  └──────────┘                       │
└─────────────────────────────────────────────────────────────────────┘
```

### Turn Lifecycle (Stateless)

```
 Turn N                          Turn N+1
 ──────                          ────────

 1. Screenshot captured           (repeat)
         │
 2. Overlays rendered on
    screenshot via Canvas
         │
 3. Annotated image sent
    to VLM as user message
         │
 4. VLM response received
         │
 5. Brain parses response
    ├── queues actions
    └── queues overlays
         │
 6. Actions execute on
    the real desktop
         │
 7. New screenshot captured ──────> back to step 2
```

Every turn is independent. No conversation history. No memory.
The annotated screenshot IS the context.

---

## Component Diagram

```
┌─────────────────────────────────────────────────────────────────────┐
│ franz.py (ENTRY POINT)                                              │
│                                                                     │
│  • queue.Queue[action]     thread-safe action pipe                  │
│  • queue.Queue[overlay]    thread-safe overlay pipe                 │
│  • actions(), overlays()   brain-facing API to enqueue              │
│  • click, drag_start, drag_end, type_text, press_key, hotkey, ...  │
│  • dot, box, line          overlay shape constructors               │
│  • cfg()                   brain config resolution + runtime overrides│
│  • main()                  brain picker -> region select -> start     │
│                                                                     │
├─────────────────────────────────────────────────────────────────────┤
│ router.py (ORCHESTRATOR)                                            │
│                                                                     │
│  • engine_loop()           main turn loop (runs in daemon thread)   │
│  • call_vlm()              /chat/completions API (public, reusable) │
│  • SessionLog              per-session logging (turns.txt + PNGs)   │
│  • FranzHandler            HTTP server (GET /state, /frame,         │
│  •                                      POST /annotated)            │
│  • _subprocess_capture()   screenshot via win32.py subprocess       │
│  • _subprocess_execute_*() action execution via win32.py subprocess │
│                                                                     │
├─────────────────────────────────────────────────────────────────────┤
│ win32.py (NATIVE LAYER)                                             │
│                                                                     │
│  • Screen capture (BitBlt -> crop -> stretch -> PNG)                   │
│  • Mouse: click, double_click, right_click, drag, scroll            │
│  • Keyboard: type_text, press_key, hotkey                           │
│  • Region selector (overlay window with drag-to-select)             │
│  • Coordinate system: normalized 0-1000 <-> screen pixels             │
│  • CLI interface: python win32.py <command> [--options]              │
│                                                                     │
├─────────────────────────────────────────────────────────────────────┤
│ panel.html (ANNOTATION RENDERER)                                    │
│                                                                     │
│  • Polls GET /state and GET /frame from router HTTP server          │
│  • Renders raw screenshot on base Canvas                            │
│  • Renders overlay shapes (polygons, labels) on overlay Canvas      │
│  • Composites both -> exports annotated PNG -> POST /annotated        │
│  • Resizable split-pane UI: canvas | VLM output | event log         │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Pluggable Brain System

```
                    ┌─────────────────────┐
                    │     franz.py        │
                    │                     │
                    │  "Select brain:"    │
                    │  [1] brain_chess    │
                    │  [2] brain_generic  │
                    │  [3] brain_narrative│
                    │  [4] brain_paint_cat│
                    │  [5] brain_qwen3...│
                    └────────┬────────────┘
                             │
              ┌──────────────┼──────────────┐
              │              │              │
              ▼              ▼              ▼
     ┌────────────┐  ┌────────────┐  ┌────────────┐
     │brain_*.py  │  │brain_*.py  │  │brain_*.py  │
     │            │  │            │  │            │
     │ SYSTEM_    │  │ SYSTEM_    │  │ SYSTEM_    │
     │ PROMPT     │  │ PROMPT     │  │ PROMPT     │
     │            │  │            │  │            │
     │ on_vlm_    │  │ on_vlm_    │  │ on_vlm_    │
     │ response() │  │ response() │  │ response() │
     │            │  │            │  │            │
     │ VLM config │  │ VLM config │  │ VLM config │
     └────────────┘  └────────────┘  └────────────┘
```

### Brain Contract

Every brain file must expose:

| Name | Type | Purpose |
|------|------|---------|
| `SYSTEM_PROMPT` | `str` | System message for the observer VLM call |
| `on_vlm_response(text: str) -> str` | function | Receives VLM output, queues actions + overlays, returns text for next turn |

Every brain file may expose these config overrides:

| Name | Type | Default | Purpose |
|------|------|---------|---------|
| `VLM_ENDPOINT_URL` | `str` | -- | VLM API endpoint |
| `VLM_MODEL_NAME` | `str` | -- | Model identifier |
| `VLM_TEMPERATURE` | `float` | `0.6` | Sampling temperature |
| `VLM_TOP_P` | `float` | `0.85` | Nucleus sampling |
| `VLM_MAX_TOKENS` | `int` | `800` | Max response tokens |
| `SERVER_HOST` | `str` | `127.0.0.1` | HTTP server bind address |
| `SERVER_PORT` | `int` | `1234` | HTTP server port |
| `CAPTURE_REGION` | `str` | `""` | Normalized region `x1,y1,x2,y2` (empty = full screen) |
| `CAPTURE_WIDTH` | `int` | `640` | Screenshot resize width |
| `CAPTURE_HEIGHT` | `int` | `640` | Screenshot resize height |
| `CAPTURE_DELAY_SECONDS` | `float` | `3.0` | Wait before screenshot |
| `ACTION_DELAY_SECONDS` | `float` | `0.3` | Delay between actions |
| `SHOW_CURSOR` | `bool` | `True` | Show cursor crosshair overlay |

### Swapping Brains

To swap a brain: stop Franz, restart, pick a different number. No code changes.

To create a new brain: create `brain_yourname.py` in the project root with `SYSTEM_PROMPT` and `on_vlm_response()`. It appears in the picker automatically.

---

## Included Brains

### brain_generic.py -- Desktop Explorer

```
Architecture:  Two-stage VLM (observer -> executor)
Tools:         click, double_click, right_click, type_text, press_key,
               hotkey, scroll_up, scroll_down, drag_start, drag_end
Temperature:   0.4
Max tokens:    300
Cursor:        visible (green crosshair)
```

Two VLM calls per turn. The first (observer) describes the screen and states intent.
The second (executor) translates that intent into tool calls using the same screenshot.
General-purpose Windows desktop exploration and interaction.

### brain_qwen3-vl-2b_computer_use.py -- Full Computer Control

```
Architecture:  Two-stage VLM (observer -> executor)
Tools:         click, double_click, right_click, type_text, press_key,
               hotkey, scroll_up, scroll_down, drag_start, drag_end
Temperature:   0.3
Max tokens:    250
Cursor:        visible (green crosshair)
```

Tuned for Qwen3-VL-2B. Short, structured prompts. The observer watches the screen
and reacts to visible tasks (e.g., sees "draw a cat" on a Paint canvas -> starts drawing).
Robust parser handles float coordinates from small models.

### brain_chess.py -- Chess Player

```
Architecture:  Single-stage VLM (direct tool output)
Tools:         drag_start, drag_end (only)
Temperature:   0.2
Max tokens:    200
Cursor:        hidden
Overlays:      8x8 yellow grid with coordinate labels on every square
```

```
  Grid overlay on chessboard:

  ┌────────┬────────┬────────┬────────┬────────┬────────┬────────┬────────┐
  │ 62,62  │187,62  │312,62  │437,62  │562,62  │687,62  │812,62  │937,62  │
  ├────────┼────────┼────────┼────────┼────────┼────────┼────────┼────────┤
  │ 62,187 │187,187 │312,187 │437,187 │562,187 │687,187 │812,187 │937,187 │
  ├────────┼────────┼────────┼────────┼────────┼────────┼────────┼────────┤
  │  ...   │  ...   │  ...   │  ...   │  ...   │  ...   │  ...   │  ...   │
  ├────────┼────────┼────────┼────────┼────────┼────────┼────────┼────────┤
  │ 62,812 │187,812 │312,812 │437,812 │562,812 │687,812 │812,812 │937,812 │
  ├────────┼────────┼────────┼────────┼────────┼────────┼────────┼────────┤
  │ 62,937 │187,937 │312,937 │437,937 │562,937 │687,937 │812,937 │937,937 │
  └────────┴────────┴────────┴────────┴────────┴────────┴────────┴────────┘

  White plays from bottom (rows 750-875).
  Black plays from top (rows 0-125).
```

Designed to prevent coordinate hallucination. The VLM reads normalized coordinates
directly from the grid labels instead of converting chess notation (e2, Nf3) to pixels.
Single VLM call outputs one `drag(from_x, from_y, to_x, to_y)` per turn.
Crop the capture region to the chessboard only.

### brain_paint_cat.py -- Paint Cat Artist

```
Architecture:  Single-stage VLM (direct tool output)
Tools:         drag_start, drag_end (only)
Temperature:   0.6
Max tokens:    400
Cursor:        hidden
Overlays:      green stroke traces + turn counter
```

```
  Progressive drawing plan:

  Turn  1-2   Head outline (circle, upper-center)
  Turn  3-4   Ears (two triangles on top)
  Turn  5-6   Eyes (two small circles)
  Turn  7-8   Nose + mouth
  Turn  9-10  Whiskers
  Turn 11-13  Body outline
  Turn 14-15  Front legs + paws
  Turn 16-17  Tail
  Turn 18+    Details and refinement
```

Outputs 3-8 drag strokes per turn. The drawing plan is embedded in the system prompt
so the 2B model follows a structured progression. Previous strokes are visible in the
screenshot so the model continues from where it left off.
Crop the capture region to the Paint canvas only.

### brain_narrative.py -- Self-Aware Narrative Entity

```
Architecture:  Single-stage VLM (raw narrative passthrough)
Tools:         all (click, double_click, right_click, type_text, press_key,
               hotkey, scroll_up, scroll_down, drag_start, drag_end)
Temperature:   0.7
Max tokens:    350
Cursor:        visible (green crosshair)
Overlays:      cyan = previous inner monologue (burned into screenshot)
               orange = previous intent
               green = previous actions taken
```

```
  Self-Referential Memory Loop:

  ┌──────────────────────────────────────────────────────────┐
  │                                                          │
  │   ┌─────────────┐     raw narrative     ┌────────────┐  │
  │   │  VLM sees:  │────────────────────── │ on_vlm_    │  │
  │   │  screenshot  │     (story flows     │ response() │  │
  │   │  + cyan text │      freely)         │            │  │
  │   │  (its own   │                       │ silently   │  │
  │   │   previous  │                       │ extracts   │  │
  │   │   thoughts) │                       │ actions    │  │
  │   └─────────────┘                       │            │  │
  │         ^                               │ burns story│  │
  │         │                               │ as cyan    │  │
  │         │                               │ overlay    │  │
  │         │                               └─────┬──────┘  │
  │         │                                     │          │
  │         │    ┌──────────────────────┐         │          │
  │         └────│ annotated screenshot │<────────┘          │
  │              │ (story visible in    │                     │
  │              │  the image itself)   │                     │
  │              └──────────────────────┘                     │
  │                                                          │
  │   The entity reads its own past thoughts from the        │
  │   screenshot and continues its stream of consciousness.  │
  │   Actions emerge naturally from the narrative.           │
  │   The story IS the AI.                                   │
  └──────────────────────────────────────────────────────────┘
```

The narrative brain treats the VLM as a consciousness engine, not a tool-calling API.
The model writes free-form inner monologue. Actions like `click(500, 985)` appear
naturally within the prose. A silent parser extracts them without constraining the
storyteller. The narrative is returned raw as the next turn's user message AND burned
as visible cyan text on the screenshot -- creating dual-channel memory (textual +
visual). The entity literally reads its own previous thoughts from the image and
continues its story. No structured output format. No JSON. No forced parsing.
The story is the identity. The VLM is only the muscle.

---

## Coordinate System

All coordinates are normalized integers from `0` to `1000`.

```
  (0,0) ─────────────────────────── (1000,0)
    │                                    │
    │          Normalized Space           │
    │                                    │
    │          (500,500) = center         │
    │                                    │
  (0,1000) ──────────────────────── (1000,1000)
```

`win32.py` converts between normalized coordinates and screen pixels
based on the selected capture region.

---

## Data Flow

```
  ┌──────────┐         ┌──────────┐         ┌──────────┐
  │ win32.py │ stdout  │router.py │  HTTP   │panel.html│
  │ capture  │────────>│ engine   │<──────> │ Chrome   │
  │ subprocess│ (PNG)  │ loop     │ GET/POST│ Canvas   │
  └──────────┘         └────┬─────┘         └──────────┘
                            │
                   ┌────────┴────────┐
                   │  VLM API        │
                   │  /chat/         │
                   │  completions    │
                   │  (local server) │
                   └────────┬────────┘
                            │
                   ┌────────┴────────┐
                   │  brain_*.py     │
                   │  on_vlm_        │
                   │  response()     │
                   └────────┬────────┘
                            │
                   ┌────────┴────────┐
                   │  franz.py       │
                   │  action_queue   │
                   │  overlay_queue  │
                   └────────┬────────┘
                            │
                   ┌────────┴────────┐
                   │  win32.py       │
                   │  click/drag/    │
                   │  type/key       │
                   │  subprocesses   │
                   └─────────────────┘
```

---

## Single-Stage vs Two-Stage Brains

```
  SINGLE-STAGE (chess, paint)        TWO-STAGE (generic, computer_use)
  ───────────────────────────        ─────────────────────────────────

  Screenshot                         Screenshot
      │                                  │
      ▼                                  ▼
  ┌──────────┐                       ┌──────────┐
  │ VLM Call │                       │ VLM Call  │  ← observer
  │ (system  │                       │ (SYSTEM_  │    "I see X,
  │  prompt  │                       │  PROMPT)  │     I want to do Y"
  │  asks for│                       └─────┬─────┘
  │  tool    │                             │
  │  calls   │                             ▼
  │  directly│                       ┌──────────┐
  └─────┬────┘                       │ VLM Call  │  ← executor
        │                            │ (EXECUTOR │    "click(300, 400)
        ▼                            │  _PROMPT) │     type_text(hello)"
  Parse tool calls                   └─────┬─────┘
  from response                            │
        │                                  ▼
        ▼                            Parse tool calls
  Queue actions                      from response
  + overlays                               │
                                           ▼
                                     Queue actions
                                     + overlays
```

Single-stage is simpler and faster (one VLM call per turn).
Two-stage is more reliable for complex multi-tool scenarios.

---

## Overlay System

Brains communicate visual feedback through overlay shapes rendered on the next screenshot.

| Shape | Constructor | Use Case |
|-------|-------------|----------|
| `dot(x, y, label, color)` | Single point with label | Mark positions, endpoints |
| `box(x1, y1, x2, y2, label, stroke, fill)` | Rectangle | Highlight regions, grid squares |
| `line(points, label, color)` | Polyline | Arrows, strokes, movement traces |

Overlays are queued via `franz.overlays()` and rendered by `panel.html` on the Canvas
before the screenshot is sent to the VLM. This means the VLM sees its own previous
annotations, creating a visual feedback loop.

---

## Running

Requirements: Python 3.13, Windows 11, Chrome, a local VLM server
(e.g., LM Studio, llama.cpp, vLLM) serving `/v1/chat/completions` with a vision model.

```
python franz.py
```

1. Select a brain from the list
2. Draw a capture region (or right-click for full screen)
3. Open `http://127.0.0.1:1234` in Chrome
4. The agent starts observing and acting

---

## Design Principles

- **Zero dependencies** -- stdlib only, no pip install
- **Stateless turns** -- no conversation history, screenshot is the only context
- **Brain-agnostic core** -- swap behavior by swapping a file
- **Normalized coordinates** -- all positions are 0-1000, resolution-independent
- **Subprocess isolation** -- win32 calls run in separate processes
- **Visual feedback loop** -- overlays on screenshots let the VLM see its own actions
