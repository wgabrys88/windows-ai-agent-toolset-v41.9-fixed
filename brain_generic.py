import base64
import re
import sys
from pathlib import Path

import franz

VLM_ENDPOINT_URL: str = "http://127.0.0.1:1235/v1/chat/completions"
VLM_MODEL_NAME: str = "qwen3-vl-2b"
VLM_TEMPERATURE: float = 0.4
VLM_TOP_P: float = 0.9
VLM_MAX_TOKENS: int = 300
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
    "You are an AI explorer controlling a Windows 11 desktop.\n"
    "You see a screenshot of the screen. A green crosshair shows cursor at [x,y].\n"
    "Colored rectangles and labels mark recent actions taken on the screen.\n"
    "Coordinates go from 0 to 1000. (0,0) is top-left, (1000,1000) is bottom-right.\n"
    "\n"
    "Your job is to explore the Windows system. Look around, open things, read what\n"
    "you find. If the user gives you a task, do it. Otherwise keep exploring.\n"
    "\n"
    "Describe what you see and what you want to do next in plain English.\n"
    "Do NOT output tool calls. Just describe your intent.\n"
    "\n"
    "Example:\n"
    "I see the Windows desktop with a taskbar at the bottom. The time shows 14:32.\n"
    "I can see icons for Edge, File Explorer, and a Recycle Bin.\n"
    "I want to open the Start menu to see what programs are installed."
)

EXECUTOR_PROMPT: str = (
    "You translate a user intention into tool calls.\n"
    "You also see the screenshot so you know exact positions of UI elements.\n"
    "\n"
    "Available tools (coordinates are integers 0 to 1000):\n"
    "  click(x, y)\n"
    "  double_click(x, y)\n"
    "  right_click(x, y)\n"
    "  type_text(text)\n"
    "  press_key(name) -- enter, tab, escape, backspace, delete, up, down, left, right\n"
    "  hotkey(combo) -- ctrl+c, alt+f4, ctrl+shift+s, win\n"
    "  scroll_up(x, y)\n"
    "  scroll_down(x, y)\n"
    "  drag_start(x, y)\n"
    "  drag_end(x, y)\n"
    "\n"
    "Output ONLY tool calls, one per line. Nothing else. No explanation.\n"
    "\n"
    "Example output:\n"
    "click(500, 980)\n"
    "type_text(notepad)\n"
    "press_key(enter)"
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
    franz.overlays(franz.dot(x1, y1, "drag_start", "#ff00ff"))
    franz.overlays(franz.dot(x2, y2, "drag_end", "#ff00ff"))


def _mark_text(label: str, color: str) -> None:
    franz.overlays(franz.box(400, 480, 600, 520, label, color))


def on_vlm_response(text: str) -> str:
    import router

    screenshot_b64: str = _latest_screenshot()
    if not screenshot_b64:
        print("Brain: no screenshot found in logs", file=sys.stderr)
        return text

    brain_module = sys.modules.get("brain")
    try:
        executor_text: str = router.call_vlm(
            screenshot_b64, text, EXECUTOR_PROMPT, brain_module,
        )
    except Exception as exc:
        print(f"Brain: executor VLM error: {exc}", file=sys.stderr)
        return text

    print(f"Brain executor: {executor_text}")

    pending_drag_x: int = -1
    pending_drag_y: int = -1

    for match in re.finditer(r"(\w+)\(([^)]*)\)", executor_text):
        name: str = match.group(1).strip().lower()
        args: str = match.group(2).strip()
        parts: list[str] = args.split(",")

        match name:
            case "click" if len(parts) >= 2:
                px, py = int(parts[0].strip()), int(parts[1].strip())
                franz.actions(franz.click(px, py))
                _mark_click(px, py, "click", "#00ff00")
            case "double_click" if len(parts) >= 2:
                px, py = int(parts[0].strip()), int(parts[1].strip())
                franz.actions(franz.double_click(px, py))
                _mark_click(px, py, "dbl_click", "#00ccff")
            case "right_click" if len(parts) >= 2:
                px, py = int(parts[0].strip()), int(parts[1].strip())
                franz.actions(franz.right_click(px, py))
                _mark_click(px, py, "r_click", "#ff8800")
            case "scroll_up" if len(parts) >= 2:
                px, py = int(parts[0].strip()), int(parts[1].strip())
                franz.actions(franz.scroll_up(px, py))
                _mark_scroll(px, py, "up", "#88ff00")
            case "scroll_down" if len(parts) >= 2:
                px, py = int(parts[0].strip()), int(parts[1].strip())
                franz.actions(franz.scroll_down(px, py))
                _mark_scroll(px, py, "down", "#ff4400")
            case "drag_start" if len(parts) >= 2:
                px, py = int(parts[0].strip()), int(parts[1].strip())
                franz.actions(franz.drag_start(px, py))
                pending_drag_x, pending_drag_y = px, py
            case "drag_end" if len(parts) >= 2:
                px, py = int(parts[0].strip()), int(parts[1].strip())
                franz.actions(franz.drag_end(px, py))
                if pending_drag_x >= 0:
                    _mark_drag(pending_drag_x, pending_drag_y, px, py)
                    pending_drag_x = -1
            case "type_text":
                franz.actions(franz.type_text(args))
                _mark_text("type:" + args[:20], "#ffff00")
            case "press_key":
                franz.actions(franz.press_key(args))
                _mark_text("key:" + args, "#ccaaff")
            case "hotkey":
                franz.actions(franz.hotkey(args))
                _mark_text("hotkey:" + args, "#ffaacc")

    return text
