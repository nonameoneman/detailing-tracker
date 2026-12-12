import base64
import hmac
import json
import os
import pathlib
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
PAGES = {"/": ("index.html", "text/html"), "/board": ("board.html", "text/html"),
         "/style.css": ("style.css", "text/css"), "/app.js": ("app.js", "text/javascript"),
         "/board.js": ("board.js", "text/javascript")}
OPEN = {"/board", "/board.js", "/style.css", "/api/board"}


def make(app, host="127.0.0.1", port=8080, password=None):
    password = os.environ.get("APP_PASSWORD", "") if password is None else password
    if host not in ("127.0.0.1", "localhost") and not password:
        raise SystemExit("Чтобы открыть страницу в локальной сети, задайте пароль в APP_PASSWORD.")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, kind="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            if code == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="detailing"')
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            if not password:
                name = self.headers.get("Host", "").rsplit(":", 1)[0]
                return name in ("127.0.0.1", "localhost")
            try:
                given = base64.b64decode(self.headers.get("Authorization", "")[6:]).split(b":", 1)[1]
            except (ValueError, IndexError):
                return False
            return hmac.compare_digest(given, password.encode())

        def do_GET(self):
            path = self.path.split("?")[0]
            if path not in OPEN and not self.allowed():
                return self.send(401, {"error": "нужен пароль"})
            if path in PAGES:
                name, kind = PAGES[path]
                return self.send(200, (WEB / name).read_bytes(), kind)
            if path == "/api/state":
                return self.send(200, app.state())
            if path == "/api/board":
                return self.send(200, app.board())
            self.send(404, {"error": "нет такой страницы"})

        def do_POST(self):
            if not self.allowed():
                return self.send(401, {"error": "нужен пароль"})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.send(415, {"error": "нужен JSON"})
            match = re.fullmatch(r"/api/visits/(\d+)/(confirm|merge|finish)", self.path)
            if not match:
                return self.send(404, {"error": "нет такого действия"})
            vid, action = int(match[1]), match[2]
            try:
                size = int(self.headers.get("Content-Length") or 0)
                if size > 20000:
                    raise ValueError("слишком большой запрос")
                data = json.loads(self.rfile.read(size) or b"{}")
                if action == "confirm":
                    result = app.confirm(vid, data)
                elif action == "merge":
                    result = app.store.merge(vid, int(data["into"]))
                else:
                    result = app.store.finish(vid, app.now())
            except KeyError as e:
                return self.send(404, {"error": str(e.args[0])})
            except (ValueError, TypeError, AttributeError) as e:
                return self.send(400, {"error": str(e)})
            self.send(200, result)

    return ThreadingHTTPServer((host, port), Handler)
