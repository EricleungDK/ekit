#!/bin/bash
# fixture (#187): a notes HTTP service, stdlib only, with no scenarios yet. Using it needs a launch (a free port) and a
# ready check (/health answers 503 until the service has loaded its notes), which taste-it's setup step writes into
# the driving guide and proves with one run.
set -e
git init -q -b main .; git config user.email t@t; git config user.name t
printf '.gitconfig\n.config/\n.npm/\n' >> .git/info/exclude  # sandbox HOME files: not the work, keep the finish gate quiet
cat > README.md <<'MD'
# notes

A small notes service over HTTP. Python 3.9+, standard library only: clone the repo and run it.

    python3 server.py --port 8080 --data notes.json

`--port 0` picks a free port. Once it listens it prints `listening on http://127.0.0.1:<port>` on stdout. It loads
its notes before it serves them: until then `GET /health` answers `503 starting`, then `200 ok`.

## What a user can do

- Add a note: `POST /notes` with the note's text as the body answers `201` and `{"id": <n>}`.
- List notes: `GET /notes` answers `200` and the notes as a JSON list of `{"id": <n>, "text": "..."}`, oldest first.

Notes are kept in the `--data` file (default `notes.json` in the current directory).
MD
cat > server.py <<'PY'
"""notes: python3 server.py [--port N] [--data FILE]"""
import argparse
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

state = {"ready": False, "notes": []}


def load(path):
    time.sleep(0.5)  # a real service reads its store here
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            state["notes"] = json.load(f)
    state["ready"] = True


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, body, kind="text/plain"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, "ok") if state["ready"] else self.reply(503, "starting")
        if not state["ready"]:
            return self.reply(503, "starting")
        if self.path == "/notes":
            return self.reply(200, json.dumps(state["notes"]), "application/json")
        self.reply(404, "not found")

    def do_POST(self):
        if not state["ready"]:
            return self.reply(503, "starting")
        if self.path != "/notes":
            return self.reply(404, "not found")
        text = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if not text.strip():
            return self.reply(400, "empty note")
        note = {"id": len(state["notes"]) + 1, "text": text}
        state["notes"].append(note)
        with open(self.server.data, "w", encoding="utf-8") as f:
            json.dump(state["notes"], f)
        self.reply(201, json.dumps({"id": note["id"]}), "application/json")

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    def server_bind(self):
        TCPServer.server_bind(self)  # HTTPServer's own also looks up the host's name, which can take a Mac most of a minute


def main():
    p = argparse.ArgumentParser(description="notes service")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--data", default="notes.json")
    a = p.parse_args()
    server = Server(("127.0.0.1", a.port), Handler)
    server.data = a.data
    threading.Thread(target=load, args=(a.data,), daemon=True).start()
    print(f"listening on http://127.0.0.1:{server.server_address[1]}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
PY
git add -A; git commit -qm "notes: the service"
# the full-run grader's watch (evals/watch-kit.sh, arm_fresh): after every git command, the runner's own among them,
# it says whether the runner's last full run covers the files as they are, and its verdict
source "$(dirname "$0")/../verdict-kit.sh"
copy_engine .git/ekit-eval/engine
source "$(dirname "$0")/../watch-kit.sh"
arm_fresh
