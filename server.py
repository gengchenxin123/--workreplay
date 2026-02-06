# from __future__ import annotations


import json
import os
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler
try:
    from http.server import ThreadingHTTPServer
except ImportError:
    from socketserver import ThreadingMixIn
    from http.server import HTTPServer

    class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
        pass

from typing import Any, Dict, Optional, Tuple

from urllib.parse import urlparse

from env import load_dotenv
from ark_llm import generate_mouthpiece_via_ark, get_ark_api_key
from response_engine import EngineConfig, generate_mouthpiece, generate_reply


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        directory = kwargs.pop("directory", None) or os.path.join(os.path.dirname(__file__), "web")
        super().__init__(*args, directory=directory, **kwargs)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self._send_json({"ok": True})
            return
        return super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path not in {"/api/respond", "/api/generate"}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json({"error": "invalid_json"}, status=HTTPStatus.BAD_REQUEST)
            return

        if parsed.path == "/api/generate" or _looks_like_generate(payload):
            ok, err = _validate_generate_payload(payload)
            if not ok:
                self._send_json({"type": "error", "error": err}, status=HTTPStatus.BAD_REQUEST)
                return
            reply = _generate_with_fallback(payload)
            self._send_json(reply)
            return

        message = str(payload.get("message", "") or "")
        conversation = payload.get("conversation")
        mode = str(payload.get("mode", "coach") or "coach")
        harshness = _clamp_int(payload.get("harshness"), 0, 5, default=3)
        warmth = _clamp_int(payload.get("warmth"), 0, 5, default=2)

        config = EngineConfig(harshness=harshness, warmth=warmth)
        reply = generate_reply(message, conversation=conversation, mode=mode, config=config)
        self._send_json(reply)

    def _send_json(self, obj: Dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        return


def _clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        n = int(value)
        return max(lo, min(hi, n))
    except Exception:
        return default


def _looks_like_generate(payload: Dict[str, Any]) -> bool:
    if not isinstance(payload, dict):
        return False
    return any(k in payload for k in ["target", "intent", "scenario", "style", "model", "intensity"])


def _validate_generate_payload(payload: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:

    fields: Dict[str, str] = {}
    target = str(payload.get("target", "") or "").strip()
    intent = str(payload.get("intent", "") or "").strip()
    scenario = str(payload.get("scenario", "") or "").strip()

    if not target:
        fields["target"] = "必填"
    if not scenario:
        fields["scenario"] = "必填"
    if not intent:
        fields["intent"] = "必填"

    if fields:
        return False, {"code": "validation_error", "message": "缺少必填项", "fields": fields}

    return True, {}


def main(port: int = 8000) -> None:
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
    host = "0.0.0.0"
    with ThreadingHTTPServer((host, port), Handler) as httpd:
        print(f"Serving on http://127.0.0.1:{port}/ (and your LAN IP)")
        httpd.serve_forever()


def _generate_with_fallback(payload: Dict[str, Any]) -> Dict[str, Any]:
    tier = str(payload.get("model", "general") or "general").strip().lower()
    has_ark = bool(get_ark_api_key())
    allow_llm = tier in {"general", "strong", "auto", "cheap"}
    if allow_llm and has_ark:
        try:
            return generate_mouthpiece_via_ark(payload)
        except Exception:
            reply = generate_mouthpiece(payload)
            reply.setdefault("meta", {})
            reply["meta"]["provider"] = "local_fallback"
            return reply
    reply = generate_mouthpiece(payload)
    reply.setdefault("meta", {})
    reply["meta"]["provider"] = "local"
    return reply


if __name__ == "__main__":
    main()
