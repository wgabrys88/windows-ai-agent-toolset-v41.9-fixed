import re
import sys

import franz

VLM_ENDPOINT_URL: str = "http://127.0.0.1:1235/v1/chat/completions"
VLM_MODEL_NAME: str = "qwen3-vl-2b"
VLM_TEMPERATURE: float = 0.2
VLM_TOP_P: float = 0.8
VLM_MAX_TOKENS: int = 200
SERVER_HOST: str = "127.0.0.1"
SERVER_PORT: int = 1234
CAPTURE_REGION: str = ""
CAPTURE_WIDTH: int = 640
CAPTURE_HEIGHT: int = 640
CAPTURE_DELAY_SECONDS: float = 3.0
ACTION_DELAY_SECONDS: float = 0.5
SHOW_CURSOR: bool = False

SQ: int = 125
HALF: int = 62
GRID_COLOR: str = "#ffff0040"
LABEL_COLOR: str = "#ffff00"
MOVE_COLOR: str = "#ff00ff"

SYSTEM_PROMPT: str = (
    "You see a chessboard screenshot. You play White.\n"
    "The board has a yellow grid overlay. Each square has a label showing "
    "its center position as (x,y) in coordinates from 0 to 1000.\n"
    "\n"
    "The grid maps the board:\n"
    "- Columns left to right: 0, 125, 250, 375, 500, 625, 750, 875\n"
    "- Rows top to bottom: 0, 125, 250, 375, 500, 625, 750, 875\n"
    "- Each square center is at column+62, row+62\n"
    "- White pieces start at the bottom (rows 750 and 875).\n"
    "- Black pieces start at the top (rows 0 and 125).\n"
    "\n"
    "Your task:\n"
    "1. Look at the board. Identify all pieces and their grid positions.\n"
    "2. Pick the best move for White.\n"
    "3. Output exactly one drag command to move the piece.\n"
    "\n"
    "Output format (one line, nothing else):\n"
    "drag(from_x, from_y, to_x, to_y)\n"
    "\n"
    "Use the center coordinates from the grid labels.\n"
    "Do NOT use chess notation like e2 or Nf3.\n"
    "Do NOT explain. Just output the drag line.\n"
    "\n"
    "Example - moving a pawn from its starting square forward two rows:\n"
    "drag(62, 812, 62, 562)"
)


def _grid_overlays() -> list[dict[str, object]]:
    overlays: list[dict[str, object]] = []
    for col in range(8):
        for row in range(8):
            x1: int = col * SQ
            y1: int = row * SQ
            x2: int = x1 + SQ
            y2: int = y1 + SQ
            cx: int = x1 + HALF
            cy: int = y1 + HALF
            overlays.append(franz.box(x1, y1, x2, y2, "", GRID_COLOR))
            overlays.append(franz.dot(cx, cy, f"{cx},{cy}", LABEL_COLOR))
    return overlays


_grid_cache: list[dict[str, object]] = _grid_overlays()


def _emit_grid() -> None:
    for ov in _grid_cache:
        franz.overlays(ov)


def _parse_int(s: str) -> int | None:
    s = s.strip()
    try:
        return int(float(s))
    except ValueError:
        return None


def on_vlm_response(text: str) -> str:
    print(f"Chess brain: {text}")

    m = re.search(r"drag\(([^)]+)\)", text)
    if not m:
        print("Chess brain: no drag found in output", file=sys.stderr)
        _emit_grid()
        return text

    parts: list[str] = m.group(1).split(",")
    if len(parts) < 4:
        print("Chess brain: drag needs 4 args", file=sys.stderr)
        _emit_grid()
        return text

    vals: list[int | None] = [_parse_int(p) for p in parts[:4]]
    if any(v is None for v in vals):
        print("Chess brain: bad coordinates in drag", file=sys.stderr)
        _emit_grid()
        return text

    fx, fy, tx, ty = vals[0], vals[1], vals[2], vals[3]

    franz.actions(franz.drag_start(fx, fy))
    franz.actions(franz.drag_end(tx, ty))

    franz.overlays(franz.line([[fx, fy], [tx, ty]], "move", MOVE_COLOR))
    franz.overlays(franz.dot(fx, fy, "from", MOVE_COLOR))
    franz.overlays(franz.dot(tx, ty, "to", MOVE_COLOR))

    _emit_grid()
    return text
