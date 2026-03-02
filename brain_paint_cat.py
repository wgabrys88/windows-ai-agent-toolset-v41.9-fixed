import re
import sys

import franz

VLM_ENDPOINT_URL: str = "http://127.0.0.1:1235/v1/chat/completions"
VLM_MODEL_NAME: str = "qwen3-vl-2b"
VLM_TEMPERATURE: float = 0.6
VLM_TOP_P: float = 0.9
VLM_MAX_TOKENS: int = 400
SERVER_HOST: str = "127.0.0.1"
SERVER_PORT: int = 1234
CAPTURE_REGION: str = ""
CAPTURE_WIDTH: int = 640
CAPTURE_HEIGHT: int = 640
CAPTURE_DELAY_SECONDS: float = 2.0
ACTION_DELAY_SECONDS: float = 0.15
SHOW_CURSOR: bool = False

STROKE_COLOR: str = "#00ff00"
PLAN_COLOR: str = "#ffaa00"

_turn_count: int = 0

SYSTEM_PROMPT: str = (
    "You are drawing a cat on a blank canvas using brush strokes.\n"
    "The canvas fills the entire image. Coordinates go from 0 to 1000.\n"
    "(0,0) is top-left. (1000,1000) is bottom-right.\n"
    "\n"
    "You draw by dragging the brush. Each drag is a straight line stroke.\n"
    "Output multiple drag commands to build the drawing step by step.\n"
    "\n"
    "Drawing plan - follow this order across turns:\n"
    "Turn 1-2: Head outline (large circle in upper-center area)\n"
    "Turn 3-4: Two pointed ears on top of the head\n"
    "Turn 5-6: Eyes (two small circles inside the head)\n"
    "Turn 7-8: Nose (small triangle) and mouth (two short curves)\n"
    "Turn 9-10: Whiskers (three lines on each side of the nose)\n"
    "Turn 11-13: Body outline below the head (oval shape)\n"
    "Turn 14-15: Front legs and paws\n"
    "Turn 16-17: Tail (curved line from body)\n"
    "Turn 18+: Add details, refine lines, thicken outlines\n"
    "\n"
    "Look at what is already drawn. Continue from where you left off.\n"
    "Do NOT redraw parts that already exist.\n"
    "\n"
    "Output format - multiple drags, one per line, nothing else:\n"
    "drag(from_x, from_y, to_x, to_y)\n"
    "drag(from_x, from_y, to_x, to_y)\n"
    "drag(from_x, from_y, to_x, to_y)\n"
    "\n"
    "Output 3-8 drag lines per turn. No text. No explanation.\n"
    "\n"
    "Example - drawing a triangle:\n"
    "drag(300, 200, 500, 200)\n"
    "drag(500, 200, 400, 400)\n"
    "drag(400, 400, 300, 200)"
)


def _parse_int(s: str) -> int | None:
    s = s.strip()
    try:
        return int(float(s))
    except ValueError:
        return None


def on_vlm_response(text: str) -> str:
    global _turn_count
    _turn_count += 1

    print(f"Paint brain turn {_turn_count}: {text}")

    drags: list[tuple[int, int, int, int]] = []
    for m in re.finditer(r"drag\(([^)]+)\)", text):
        parts: list[str] = m.group(1).split(",")
        if len(parts) < 4:
            continue
        vals: list[int | None] = [_parse_int(p) for p in parts[:4]]
        if any(v is None for v in vals):
            continue
        drags.append((vals[0], vals[1], vals[2], vals[3]))

    if not drags:
        print("Paint brain: no drags found", file=sys.stderr)
        return text

    for fx, fy, tx, ty in drags:
        franz.actions(franz.drag_start(fx, fy))
        franz.actions(franz.drag_end(tx, ty))

    for i, (fx, fy, tx, ty) in enumerate(drags):
        franz.overlays(franz.line(
            [[fx, fy], [tx, ty]], f"s{i+1}", STROKE_COLOR,
        ))

    franz.overlays(franz.dot(
        50, 50, f"turn {_turn_count} | {len(drags)} strokes", PLAN_COLOR,
    ))

    return text
