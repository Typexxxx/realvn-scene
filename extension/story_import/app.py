import argparse
import datetime
import json
import sys
import tempfile
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# ComfyUI's embedded Python does not put the script's own folder on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cards import PNG_SIG, CardError, import_card, read_card
from chats import ChatError, import_chat_auto


def detect_kind(data):
    if data.startswith(PNG_SIG) or data.startswith(b"PK\x03\x04"):
        return "card"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "card"
    try:
        obj = json.loads(text)
    except Exception:
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                line_obj = json.loads(line)
            except Exception:
                continue
            if isinstance(line_obj, dict):
                return "chat"
        return "card"
    if isinstance(obj, dict) and ("mes" in obj or "user_name" in obj):
        return "chat"
    return "card"


def import_file(data, filename, stories_dir):
    name = Path(filename).name if filename else ""
    if not name:
        name = "upload"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / name
        path.write_bytes(data)
        kind = detect_kind(data)
        if kind == "card":
            folder = import_card(path, stories_dir)
            card = read_card(folder / "card.json")
            card_name = card["data"]["name"]
            return {"folder": folder.name, "name": card_name, "kind": "card", "joined": False}
        folder, joined = import_chat_auto(path, stories_dir)
        card = read_card(folder / "card.json")
        card_name = card["data"]["name"]
        return {"folder": folder.name, "name": card_name, "kind": "chat", "joined": joined}


def list_stories(stories_dir):
    stories = Path(stories_dir)
    if not stories.is_dir():
        return []
    out = []
    for sub in stories.iterdir():
        if not sub.is_dir():
            continue
        card_path = sub / "card.json"
        try:
            card = read_card(card_path)
        except CardError:
            continue
        data = card.get("data") if isinstance(card.get("data"), dict) else card
        name = data.get("name")
        if not isinstance(name, str) or not name:
            continue
        kind = "card"
        try:
            if "made from a chat" in (sub / "source.txt").read_text(encoding="utf-8"):
                kind = "chat"
        except OSError:
            pass
        messages = 0
        try:
            for line in (sub / "chat.jsonl").read_text(encoding="utf-8-sig").splitlines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if isinstance(obj, dict) and "mes" in obj:
                    messages += 1
        except OSError:
            pass
        try:
            imported = datetime.datetime.fromtimestamp(card_path.stat().st_mtime).isoformat()
        except OSError:
            continue
        out.append({"folder": sub.name, "name": name, "kind": kind,
                    "messages": messages, "imported": imported})
    out.sort(key=lambda s: s["imported"], reverse=True)
    return out


def make_server(stories_dir, port=8197, page=None, host="127.0.0.1"):
    stories = Path(stories_dir)
    page_path = Path(page) if page is not None else Path(__file__).resolve().parent / "index.html"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status, body, ctype):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, obj):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                try:
                    body = page_path.read_bytes()
                except OSError:
                    self._json(404, {"error": "not found"})
                    return
                self._send(200, body, "text/html; charset=utf-8")
            elif parsed.path == "/api/stories":
                self._json(200, list_stories(stories))
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/api/import":
                self._json(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            data = self.rfile.read(length) if length > 0 else b""
            if not data:
                self._json(400, {"error": "empty upload"})
                return
            qs = urllib.parse.parse_qs(parsed.query)
            filename = (qs.get("filename") or [""])[0]
            try:
                result = import_file(data, filename, stories)
            except (CardError, ChatError) as exc:
                self._json(400, {"error": str(exc)})
                return
            except Exception as exc:
                self._json(400, {"error": str(exc)})
                return
            self._json(200, result)

    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8197)
    parser.add_argument("--stories", default=str(Path(__file__).resolve().parent / "stories"))
    args = parser.parse_args(argv)
    server = make_server(args.stories, port=args.port)
    print(f"Story importer: http://127.0.0.1:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    main()
