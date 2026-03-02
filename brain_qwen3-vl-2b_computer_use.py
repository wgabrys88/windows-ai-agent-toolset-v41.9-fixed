import base64
import re
import sys
from pathlib import Path

import franz

VLM_ENDPOINT_URL: str = "http://127.0.0.1:1235/v1/chat/completions"
VLM_MODEL_NAME: str = "qwen3-vl-2b"
VLM_TEMPERATURE: float = 0.3
VLM_TOP_P: float = 0.85
VLM_MAX_TOKENS: int = 250
SERVER_HOST: str = "127.0.0.1"
SERVER_PORT: int = 1234
CAPTURE_REGION: str = ""
CAPTURE_WIDTH: int = 640
CAPTURE_HEIGHT: int = 640
CAPTURE_DELAY_SECONDS: float = 2.5
ACTION_DELAY_SECONDS: float = 0.3
SHOW_CURSOR: bool = True

MARK_SIZE: int = 20
ARROW_LEN: int = 60

SYSTEM_PROMPT: str = (
    "You control a Windows 11 computer. You see a screenshot.\n"
    "A green crosshair marks the cursor position [x,y].\n"
    "Coordinates: 0-1000. Top-left is (0,0). Bottom-right is (1000,1000).\n"
    "\n"
    "Rules:\n"
    "1. Describe what you see on screen in 1-2 sentences.\n"
    "2. If you see a task or instruction anywhere on screen (for example "
    "text saying \"draw a cat\", a dialog asking for input, an error to dismiss, "
    "a form to fill), do that task.\n"
    "3. If there is no visible task, explore: open menus, click icons, scroll, "
    "read content.\n"
    "4. State your next action clearly: what you will do and why.\n"
    "5. Do NOT write tool calls. Only describe your intent.\n"
    "\n"
    "Example:\n"
    "I see Paint open with a blank canvas. The text \"draw a cat\" is written "
    "at the top. I will use the brush tool to draw a cat shape on the canvas. "
    "First I will click the brush tool in the toolbar."
)

EXECUTOR_PROMPT: str = (
    "Convert the user's intention into tool calls.\n"
    "You see the same screenshot. Use exact positions of UI elements.\n"
    "\n"
    "Tools (x and y are integers 0-1000):\n"
    "click(x, y)\n"
    "double_click(x, y)\n"
    "right_click(x, y)\n"
    "type_text(text)\n"
    "press_key(name)\n"
    "hotkey(combo)\n"
    "scroll_up(x, y)\n"
    "scroll_down(x, y)\n"
    "drag_start(x, y)\n"
    "drag_end(x, y)\n"
    "\n"
    "press_key names: enter, tab, escape, backspace, delete, up, down, left, right\n"
    "hotkey examples: ctrl+c, alt+f4, ctrl+shift+s, win\n"
    "\n"
    "Output ONLY tool calls. One per line. No text. No explanation.\n"
    "\n"
    "Example:\n"
    "click(120, 45)\n"
    "drag_start(300, 400)\n"
    "drag_end(500, 350)"
)


def _latest_screenshot() -> str:
    logs_dir: Path = Path(__file__).resolve().parent / "logs"
    if not logs_dir.exists():
        return ""
    all_pngs: list[Path] = sorted(logs_dir.rglob("*.png"))
    if not all_pngs:
        return ""
    return base64.b64encode(all_pngs[-1].read_bytes()).decode("ascii")


def _mark_click(x: int, y: int, label: str, color: str) -> None:
    h: int = MARK_SIZE // 2
    franz.overlays(franz.box(x - h, y - h, x + h, y + h, label, color))


def _mark_scroll(x: int, y: int, direction: str, color: str) -> None:
    tip: int = y - ARROW_LEN if direction == "up" else y + ARROW_LEN
    franz.overlays(franz.line([[x, y], [x, tip]], direction, color))
    franz.overlays(franz.dot(x, tip, "", color))


def _mark_drag(x1: int, y1: int, x2: int, y2: int) -> None:
    franz.overlays(franz.line([[x1, y1], [x2, y2]], "drag", "#ff00ff"))
    franz.overlays(franz.dot(x1, y1, "start", "#ff00ff"))
    franz.overlays(franz.dot(x2, y2, "end", "#ff00ff"))


def _mark_text(label: str, color: str) -> None:
    franz.overlays(franz.box(400, 480, 600, 520, label, color))


def _parse_int(s: str) -> int | None:
    s = s.strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def _parse_xy(parts: list[str]) -> tuple[int, int] | None:
    if len(parts) < 2:
        return None
    x: int | None = _parse_int(parts[0])
    y: int | None = _parse_int(parts[1])
    if x is None or y is None:
        return None
    return x, y


def _execute_tool_lines(executor_text: str) -> None:
    pending_drag_x: int = -1
    pending_drag_y: int = -1

    for m in re.finditer(r"(\w+)\(([^)]*)\)", executor_text):
        name: str = m.group(1).strip().lower()
        raw_args: str = m.group(2).strip()
        parts: list[str] = [p.strip() for p in raw_args.split(",")]

        match name:
            case "click":
                if xy := _parse_xy(parts):
                    franz.actions(franz.click(*xy))
                    _mark_click(*xy, "click", "#00ff00")
            case "double_click":
                if xy := _parse_xy(parts):
                    franz.actions(franz.double_click(*xy))
                    _mark_click(*xy, "dbl", "#00ccff")
            case "right_click":
                if xy := _parse_xy(parts):
                    franz.actions(franz.right_click(*xy))
                    _mark_click(*xy, "rclick", "#ff8800")
            case "scroll_up":
                if xy := _parse_xy(parts):
                    franz.actions(franz.scroll_up(*xy))
                    _mark_scroll(*xy, "up", "#88ff00")
            case "scroll_down":
                if xy := _parse_xy(parts):
                    franz.actions(franz.scroll_down(*xy))
                    _mark_scroll(*xy, "down", "#ff4400")
            case "drag_start":
                if xy := _parse_xy(parts):
                    franz.actions(franz.drag_start(*xy))
                    pending_drag_x, pending_drag_y = xy
            case "drag_end":
                if xy := _parse_xy(parts):
                    franz.actions(franz.drag_end(*xy))
                    if pending_drag_x >= 0:
                        _mark_drag(pending_drag_x, pending_drag_y, *xy)
                        pending_drag_x = -1
            case "type_text":
                franz.actions(franz.type_text(raw_args))
                _mark_text(f"type:{raw_args[:20]}", "#ffff00")
            case "press_key":
                franz.actions(franz.press_key(raw_args))
                _mark_text(f"key:{raw_args}", "#ccaaff")
            case "hotkey":
                franz.actions(franz.hotkey(raw_args))
                _mark_text(f"hk:{raw_args}", "#ffaacc")


def on_vlm_response(text: str) -> str:
    import router

    screenshot_b64: str = _latest_screenshot()
    if not screenshot_b64:
        print("Brain: no screenshot in logs", file=sys.stderr)
        return text

    brain_module = sys.modules.get("brain")
    try:
        executor_text: str = router.call_vlm(
            screenshot_b64, text, EXECUTOR_PROMPT, brain_module,
        )
    except Exception as exc:
        print(f"Brain: executor error: {exc}", file=sys.stderr)
        return text

    print(f"Executor: {executor_text}")
    _execute_tool_lines(executor_text)
    return text
