import base64
import http.server
import json
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import franz

HERE: Path = franz.HERE
PANEL_PATH: Path = franz.PANEL_PATH
WIN32_PATH: Path = franz.WIN32_PATH

CURSOR_ARM: int = 12
CURSOR_LABEL_OFFSET: int = 18
CURSOR_LABEL_LIMIT: int = 980
CURSOR_FONT_SIZE: int = 11
DEFAULT_CURSOR_POS: int = 500
MIN_ANNOTATION_LENGTH: int = 100
VLM_TIMEOUT: int = 120


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")


class SessionLog:
    def __init__(self, session_dir: Path, turns_file: Path) -> None:
        self.session_dir: Path = session_dir
        self.turns_file: Path = turns_file

    @staticmethod
    def create() -> "SessionLog":
        logs_root: Path = HERE / "logs"
        logs_root.mkdir(exist_ok=True)
        session_dir: Path = logs_root / _utc_stamp()
        session_dir.mkdir(exist_ok=True)
        return SessionLog(session_dir=session_dir, turns_file=session_dir / "turns.txt")

    def write_turn(self, turn: int, label: str, text: str) -> None:
        with self.turns_file.open("a", encoding="utf-8") as handle:
            handle.write(f"--- TURN {turn} | {_utc_stamp()} | {label} ---\n{text}\n")

    def save_png(self, data_b64: str) -> None:
        (self.session_dir / f"{_utc_stamp()}.png").write_bytes(base64.b64decode(data_b64))


class _ServerState:
    def __init__(self) -> None:
        self.phase: str = "init"
        self.turn: int = 0
        self.raw_b64: str = ""
        self.raw_seq: int = 0
        self.overlays: list[dict[str, Any]] = []
        self.pending_seq: int = 0
        self.annotated_seq: int = -1
        self.annotated_b64: str = ""
        self.annotated_ready: threading.Event = threading.Event()
        self.display_text: str = ""
        self.display_actions: list[dict[str, Any]] = []
        self.error_text: str = ""
        self.lock: threading.Lock = threading.Lock()


_STATE: _ServerState = _ServerState()


class _PanelReady:
    def __init__(self) -> None:
        self._event: threading.Event = threading.Event()
        self._connected: bool = False

    def signal(self) -> None:
        if not self._connected:
            self._connected = True
            self._event.set()
            print("Panel connected.")

    def wait(self) -> None:
        print("Waiting for panel to connect...")
        self._event.wait()


_BRIDGE: _PanelReady = _PanelReady()


def _subprocess_capture(brain: Any) -> str:
    cmd: list[str] = [sys.executable, str(WIN32_PATH), "capture"]
    region: str = franz.cfg(brain, "CAPTURE_REGION", "")
    if region:
        cmd.extend(["--region", region])
    width: int = franz.cfg(brain, "CAPTURE_WIDTH", 640, int)
    height: int = franz.cfg(brain, "CAPTURE_HEIGHT", 640, int)
    cmd.extend(["--width", str(width), "--height", str(height)])
    proc: subprocess.CompletedProcess[bytes] = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        print(f"Capture failed: rc={proc.returncode}", file=sys.stderr)
        return ""
    return base64.b64encode(proc.stdout).decode("ascii")


def _subprocess_cursor_pos(brain: Any) -> tuple[int, int]:
    cmd: list[str] = [sys.executable, str(WIN32_PATH), "cursor_pos"]
    region: str = franz.cfg(brain, "CAPTURE_REGION", "")
    if region:
        cmd.extend(["--region", region])
    proc: subprocess.CompletedProcess[bytes] = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0 or not proc.stdout:
        return DEFAULT_CURSOR_POS, DEFAULT_CURSOR_POS
    parts: list[str] = proc.stdout.decode("ascii").strip().split(",")
    if len(parts) != 2:
        return DEFAULT_CURSOR_POS, DEFAULT_CURSOR_POS
    return int(parts[0]), int(parts[1])


def _action_xy_str(action: dict[str, Any]) -> str:
    return f"{int(action.get('x', DEFAULT_CURSOR_POS))},{int(action.get('y', DEFAULT_CURSOR_POS))}"


def _subprocess_execute_one(action: dict[str, Any], brain: Any) -> None:
    action_type: str = str(action.get("type", ""))
    params_str: str = str(action.get("params", ""))
    region: str = franz.cfg(brain, "CAPTURE_REGION", "")
    cmd: list[str] = [sys.executable, str(WIN32_PATH)]
    match action_type:
        case "click":
            cmd.extend(["click", "--pos", _action_xy_str(action)])
        case "double_click":
            cmd.extend(["double_click", "--pos", _action_xy_str(action)])
        case "right_click":
            cmd.extend(["right_click", "--pos", _action_xy_str(action)])
        case "type_text":
            cmd.extend(["type_text", "--text", params_str])
        case "press_key":
            cmd.extend(["press_key", "--key", params_str])
        case "hotkey":
            cmd.extend(["hotkey", "--keys", params_str])
        case "scroll_up":
            cmd.extend(["scroll_up", "--pos", _action_xy_str(action)])
        case "scroll_down":
            cmd.extend(["scroll_down", "--pos", _action_xy_str(action)])
        case _:
            print(f"Unknown action type: {action_type}", file=sys.stderr)
            return
    if region:
        cmd.extend(["--region", region])
    result: subprocess.CompletedProcess[bytes] = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        print(f"Action {action_type} failed: rc={result.returncode}", file=sys.stderr)


def _subprocess_execute_drag(from_action: dict[str, Any], to_action: dict[str, Any], brain: Any) -> None:
    cmd: list[str] = [
        sys.executable, str(WIN32_PATH), "drag",
        "--from_pos", _action_xy_str(from_action),
        "--to_pos", _action_xy_str(to_action),
    ]
    region: str = franz.cfg(brain, "CAPTURE_REGION", "")
    if region:
        cmd.extend(["--region", region])
    subprocess.run(cmd, capture_output=True)


def call_vlm(image_b64: str, user_text: str, system_prompt: str, brain: Any) -> str:
    user_content: list[dict[str, Any]] = []
    if user_text:
        user_content.append({"type": "text", "text": user_text})
    user_content.append({
        "type": "image_url",
        "image_url": {"url": f"data:image/png;base64,{image_b64}"},
    })
    body: bytes = json.dumps({
        "model": franz.cfg(brain, "VLM_MODEL_NAME", ""),
        "temperature": franz.cfg(brain, "VLM_TEMPERATURE", 0.6, float),
        "top_p": franz.cfg(brain, "VLM_TOP_P", 0.85, float),
        "max_tokens": franz.cfg(brain, "VLM_MAX_TOKENS", 800, int),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    }).encode("utf-8")
    endpoint: str = franz.cfg(brain, "VLM_ENDPOINT_URL", "")
    req: urllib.request.Request = urllib.request.Request(
        endpoint, data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=VLM_TIMEOUT) as resp:
            resp_obj = json.loads(resp.read().decode("utf-8"))
        choices = resp_obj.get("choices", [])
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message", {})
            if isinstance(msg, dict):
                content = msg.get("content", "")
                if isinstance(content, str):
                    return content
    except Exception as exc:
        print(f"VLM error: {exc}", file=sys.stderr)
    return ""


def _make_cursor_overlay(cx: int, cy: int) -> dict[str, Any]:
    return {
        "points": [
            [cx - CURSOR_ARM, cy], [cx + CURSOR_ARM, cy],
            [cx, cy], [cx, cy - CURSOR_ARM], [cx, cy + CURSOR_ARM],
        ],
        "closed": False,
        "stroke": "#00ff00",
        "fill": "",
        "label": f"[{cx},{cy}]",
        "label_position": [
            min(cx + CURSOR_LABEL_OFFSET, CURSOR_LABEL_LIMIT),
            min(cy + CURSOR_LABEL_OFFSET, CURSOR_LABEL_LIMIT),
        ],
        "label_style": {
            "font_size": CURSOR_FONT_SIZE,
            "bg": "#000000",
            "color": "#00ff00",
            "align": "left",
        },
    }


def _wait_for_annotation(raw_b64: str, frame_overlays: list[dict[str, Any]]) -> str:
    with _STATE.lock:
        _STATE.phase = "annotating"
        _STATE.raw_b64 = raw_b64
        _STATE.raw_seq += 1
        _STATE.overlays = frame_overlays
        _STATE.pending_seq = _STATE.raw_seq
        _STATE.annotated_seq = -1
        _STATE.annotated_b64 = ""
        _STATE.annotated_ready.clear()
    _STATE.annotated_ready.wait()
    with _STATE.lock:
        return _STATE.annotated_b64


def engine_loop(brain: Any, session: SessionLog) -> None:
    system_prompt: str = str(getattr(brain, "SYSTEM_PROMPT", ""))
    on_vlm_response_fn = getattr(brain, "on_vlm_response")
    capture_delay: float = franz.cfg(brain, "CAPTURE_DELAY_SECONDS", 3.0, float)
    action_delay: float = franz.cfg(brain, "ACTION_DELAY_SECONDS", 0.3, float)
    show_cursor: bool = franz.cfg(brain, "SHOW_CURSOR", True, bool)
    previous_user_text: str = ""
    last_cursor_pos: tuple[int, int] = (DEFAULT_CURSOR_POS, DEFAULT_CURSOR_POS)

    _BRIDGE.wait()

    if capture_delay > 0:
        time.sleep(capture_delay)
    raw_b64: str = _subprocess_capture(brain)
    if not raw_b64:
        print("ERROR: Initial capture failed", file=sys.stderr)
        return

    if show_cursor:
        last_cursor_pos = _subprocess_cursor_pos(brain)
    initial_overlays: list[dict[str, Any]] = []
    if show_cursor:
        initial_overlays.append(_make_cursor_overlay(*last_cursor_pos))

    annotated_b64: str = _wait_for_annotation(raw_b64, initial_overlays)
    session.save_png(annotated_b64)

    while True:
        with _STATE.lock:
            _STATE.turn += 1
            current_turn: int = _STATE.turn
            _STATE.phase = "calling_vlm"

        user_text_for_vlm: str = (
            f"Previous: {previous_user_text}"
            if previous_user_text
            else "What do you see? What should you do?"
        )
        session.write_turn(current_turn, "INPUT", user_text_for_vlm)

        vlm_response: str = call_vlm(annotated_b64, user_text_for_vlm, system_prompt, brain)
        session.write_turn(current_turn, "OUTPUT", vlm_response)

        if not vlm_response:
            with _STATE.lock:
                _STATE.phase = "error"
                _STATE.error_text = "VLM returned empty"
            print("WARN: VLM returned empty response", file=sys.stderr)
            time.sleep(2.0)
            continue

        with _STATE.lock:
            _STATE.error_text = ""
            _STATE.phase = "parsing"

        try:
            user_text_out: str = on_vlm_response_fn(vlm_response)
        except Exception as exc:
            print(f"on_vlm_response error: {exc}", file=sys.stderr)
            user_text_out = vlm_response

        pipe_actions: list[dict[str, Any]] = franz.drain_queue(franz.action_queue)
        pipe_overlays: list[dict[str, Any]] = franz.drain_queue(franz.overlay_queue)

        with _STATE.lock:
            _STATE.display_text = vlm_response
            _STATE.display_actions = list(pipe_actions)
            _STATE.phase = "executing"

        executed_count: int = 0
        pending_drag: dict[str, Any] | None = None
        for action in pipe_actions:
            action_type: str = str(action.get("type", ""))
            if action_type == "drag_start":
                pending_drag = action
                continue
            if action_type == "drag_end" and pending_drag is not None:
                _subprocess_execute_drag(pending_drag, action, brain)
                pending_drag = None
                last_cursor_pos = _subprocess_cursor_pos(brain)
                continue
            if executed_count > 0:
                time.sleep(action_delay)
            _subprocess_execute_one(action, brain)
            executed_count += 1
            last_cursor_pos = _subprocess_cursor_pos(brain)

        print(f"Turn {current_turn}: {executed_count} actions executed")

        with _STATE.lock:
            _STATE.phase = "capturing"

        if capture_delay > 0:
            time.sleep(capture_delay)
        raw_b64 = _subprocess_capture(brain)
        if not raw_b64:
            print("WARN: Post-action capture failed, retrying", file=sys.stderr)
            time.sleep(1.0)
            continue

        if show_cursor:
            last_cursor_pos = _subprocess_cursor_pos(brain)
        final_overlays: list[dict[str, Any]] = list(pipe_overlays)
        if show_cursor:
            final_overlays.append(_make_cursor_overlay(*last_cursor_pos))

        annotated_b64 = _wait_for_annotation(raw_b64, final_overlays)
        session.save_png(annotated_b64)
        previous_user_text = user_text_out if isinstance(user_text_out, str) else vlm_response


class FranzHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format_str: str, *args: object) -> None:
        pass

    def _send_json(self, code: int, data: dict[str, Any]) -> None:
        body: bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def _send_html(self, code: int, html_bytes: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html_bytes)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(html_bytes)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def do_GET(self) -> None:
        path: str = self.path.split("?", 1)[0]
        match path:
            case "/" | "/index.html":
                self._send_html(200, PANEL_PATH.read_bytes())
            case "/state":
                _BRIDGE.signal()
                with _STATE.lock:
                    self._send_json(200, {
                        "phase": _STATE.phase,
                        "turn": _STATE.turn,
                        "pending_seq": _STATE.pending_seq,
                        "annotated_seq": _STATE.annotated_seq,
                        "raw_seq": _STATE.raw_seq,
                        "error": _STATE.error_text,
                        "display": {
                            "text": _STATE.display_text,
                            "actions": _STATE.display_actions,
                        },
                        "msg_id": _STATE.turn,
                    })
            case "/frame":
                with _STATE.lock:
                    self._send_json(200, {
                        "seq": _STATE.pending_seq,
                        "raw_b64": _STATE.raw_b64,
                        "overlays": _STATE.overlays,
                    })
            case _:
                self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        path: str = self.path.split("?", 1)[0]
        content_length: int = int(self.headers.get("Content-Length", "0"))
        body: bytes = self.rfile.read(content_length) if content_length > 0 else b""
        match path:
            case "/annotated":
                try:
                    parsed: Any = json.loads(body.decode("utf-8"))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    self._send_json(400, {"ok": False, "err": "bad json"})
                    return
                if not isinstance(parsed, dict):
                    self._send_json(400, {"ok": False, "err": "bad json"})
                    return
                seq_val: Any = parsed.get("seq")
                img_val: Any = parsed.get("image_b64", "")
                with _STATE.lock:
                    expected: int = _STATE.pending_seq
                if seq_val != expected:
                    self._send_json(409, {"ok": False, "err": f"seq mismatch got={seq_val} want={expected}"})
                    return
                if not isinstance(img_val, str) or len(img_val) < MIN_ANNOTATION_LENGTH:
                    self._send_json(400, {"ok": False, "err": "image too short"})
                    return
                with _STATE.lock:
                    _STATE.annotated_b64 = img_val
                    _STATE.annotated_seq = expected
                _STATE.annotated_ready.set()
                self._send_json(200, {"ok": True, "seq": expected})
            case _:
                self._send_json(404, {"error": "not found"})

    def do_OPTIONS(self) -> None:
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()
