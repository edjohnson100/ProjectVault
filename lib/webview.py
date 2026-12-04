"""
A tiny local web server so the Search tab can also run in a normal browser window (bigger view).

The browser loads the same ProjectVault_Index.html / script.js / style.css as the palette; the
page's bridge (sendToFusion) posts to /api here instead of adsk.fusionSendData, and the reply is
the same [action, payload] messages Fusion would have pushed with sendInfoToHTML.

Safety, because this is a server inside Fusion:
  * binds 127.0.0.1 only, on a random port, and only while the user has asked for it;
  * the page URL carries a random token that becomes an HttpOnly SameSite=Strict cookie; every
    other request needs that cookie, and the Host header must be this server (blocks DNS rebinding);
  * only the three page files are served, and only whitelisted actions are accepted;
  * handlers run on server threads, so they must be Fusion-free (file reads, OS calls). Anything
    that needs the Fusion API is handed to the main thread by the caller (a custom event).

Pure stdlib; knows nothing about adsk.
"""
import os
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

PAGE_FILES = {
    '/': ('ProjectVault_Index.html', 'text/html; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/script.js': ('script.js', 'application/javascript; charset=utf-8'),
}
COOKIE = 'pv_token'


class SearchServer:
    def __init__(self, resources_dir, handlers):
        """`handlers` is {action: fn(data dict) -> list of [action, payload dict]}."""
        self.resources_dir = resources_dir
        self.handlers = handlers
        self.token = secrets.token_urlsafe(24)
        self.httpd = None
        self.port = 0

    @property
    def running(self):
        return self.httpd is not None

    def url(self):
        return f'http://127.0.0.1:{self.port}/?t={self.token}'

    def start(self):
        if self.httpd:
            return self.url()
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep Fusion's console quiet
                pass

            def _host_ok(self):
                return (self.headers.get('Host') or '') in (f'127.0.0.1:{server.port}', f'localhost:{server.port}')

            def _cookie_ok(self):
                for part in (self.headers.get('Cookie') or '').split(';'):
                    name, _, value = part.strip().partition('=')
                    if name == COOKIE and secrets.compare_digest(value, server.token):
                        return True
                return False

            def _send(self, code, body, ctype, extra=None):
                data = body if isinstance(body, bytes) else body.encode('utf-8')
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if not self._host_ok():
                    return self._send(403, 'Forbidden', 'text/plain')
                parsed = urlparse(self.path)
                extra = {}
                if parsed.path == '/':
                    token = (parse_qs(parsed.query).get('t') or [''])[0]
                    if secrets.compare_digest(token, server.token):
                        extra['Set-Cookie'] = f'{COOKIE}={server.token}; Path=/; HttpOnly; SameSite=Strict'
                    elif not self._cookie_ok():
                        return self._send(403, 'This link has expired. Click "Open in browser" in ProjectVault again.', 'text/plain')
                elif not self._cookie_ok():
                    return self._send(403, 'Forbidden', 'text/plain')
                entry = PAGE_FILES.get(parsed.path)
                if not entry:
                    return self._send(404, 'Not found', 'text/plain')
                try:
                    with open(os.path.join(server.resources_dir, entry[0]), 'rb') as f:
                        self._send(200, f.read(), entry[1], extra)
                except OSError:
                    self._send(404, 'Not found', 'text/plain')

            def do_POST(self):
                if not self._host_ok() or not self._cookie_ok() or urlparse(self.path).path != '/api':
                    return self._send(403, 'Forbidden', 'text/plain')
                try:
                    length = int(self.headers.get('Content-Length') or 0)
                    if length > 100_000:
                        return self._send(413, 'Too large', 'text/plain')
                    data = json.loads(self.rfile.read(length) or b'{}')
                    handler = server.handlers.get(data.get('action'))
                    messages = handler(data) if handler else [['notification', {'type': 'error', 'message': 'Not available in the browser view'}]]
                except Exception as err:
                    messages = [['notification', {'type': 'error', 'message': f'Error: {err}'}]]
                self._send(200, json.dumps({'messages': messages}), 'application/json')

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, name='ProjectVaultSearchServer', daemon=True).start()
        return self.url()

    def stop(self):
        httpd, self.httpd = self.httpd, None
        if httpd:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                pass
