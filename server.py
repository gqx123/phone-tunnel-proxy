# -*- coding: utf-8 -*-
"""局域网 Web 服务：python server.py 启动，Ctrl+C 或结束进程停止"""
import http.server
import os
import socketserver

PORT = 8123
ROOT = os.path.dirname(os.path.abspath(__file__))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def do_GET(self):
        if self.path == "/__list__":
            import os, json as _json
            items = []
            for name in os.listdir(ROOT):
                p = os.path.join(ROOT, name)
                if os.path.isfile(p):
                    size = os.path.getsize(p)
                    size = f"{size/1024:.1f} KB" if size < 1024*1024 else f"{size/1024/1024:.1f} MB"
                    items.append({"name": name, "size": size})
            body = _json.dumps(items).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, fmt, *args):
        print("[access]", self.client_address[0], "-", fmt % args, flush=True)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == "__main__":
    with Server(("0.0.0.0", PORT), Handler) as httpd:
        print(f"service running on port {PORT}", flush=True)
        httpd.serve_forever()
