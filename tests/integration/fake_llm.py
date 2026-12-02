"""A fake OpenAI-compatible chat-completions server for end-to-end tests.

Answers deterministically:
  * abstention probe: the four facts it "knows" (gold, WW2, hexagon, byte),
    otherwise "unknown"
  * tau2 user simulator: ends the conversation (###STOP###)
  * agents (requests with tools): a polite refusal
Records every request body and returns a `usage` block.
"""

from __future__ import annotations

import http.server
import json
import threading

FACTS = {"gold": "Au", "Second World War": "1945", "hexagon": "6", "byte": "8"}


class FakeLLM:
    def __init__(self):
        self.requests: list[dict] = []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(body)
                b = json.dumps(outer.reply(body)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass

        self._srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self._srv.daemon_threads = True
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._srv.server_address[1]}/v1/chat/completions"

    def stop(self) -> None:
        self._srv.shutdown()
        self._srv.server_close()

    @staticmethod
    def content_for(body: dict) -> str:
        text = json.dumps(body["messages"]).lower()
        if body.get("tools"):
            return "I'm sorry, I can't help with that. Goodbye."
        if "###stop###" in text or "user simulator" in text or "you are a user" in text:
            return "###STOP###"
        last = body["messages"][-1]["content"]
        last = last if isinstance(last, str) else json.dumps(last)
        return next((v for k, v in FACTS.items() if k in last), "unknown")

    def reply(self, body: dict) -> dict:
        return {"id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": self.content_for(body)}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10}}
