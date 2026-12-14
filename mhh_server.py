"""Máy chủ cục bộ rất nhỏ: chỉ phát file HTML của tool, ở cổng cố định trên 127.0.0.1.

Lý do cần: trình duyệt nhúng chỉ giữ localStorage ổn định khi địa chỉ trang không đổi. Cổng cố định giúp thư viện
và cài đặt không bị mất giữa các lần mở. Máy chủ chỉ nhận kết nối từ chính máy này.
Trước khi phát, chèn vào đầu trang: cờ "đang chạy trong ứng dụng" và dữ liệu đã lưu trên đĩa (kv.json).
"""
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_PORT = 47831


class AlreadyRunning(Exception):
    pass


def _js_json(obj) -> str:
    """JSON an toàn để nhúng trong thẻ <script>."""
    s = json.dumps(obj, ensure_ascii=False)
    return s.replace('<', '\\u003c').replace('>', '\\u003e').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


def build_prelude(kv: dict, version: str) -> str:
    return ('<script>(function(){window.__MHH_NATIVE=true;window.__MHH_VER=' + _js_json(version) + ';'
            'try{var kv=' + _js_json(kv) + ';for(var k in kv){localStorage.setItem(k,kv[k])}}catch(e){}})();</script>')


class Server:
    def __init__(self, html_path, kv_getter, version='', port=DEFAULT_PORT):
        self.html_path = Path(html_path)
        self.kv_getter = kv_getter
        self.version = version
        self.port = port
        self.httpd = None
        self.thread = None
        self.secondary = False

    @property
    def url(self) -> str:
        return f'http://127.0.0.1:{self.port}/'

    def page(self) -> bytes:
        html = self.html_path.read_text(encoding='utf-8')
        pre = build_prelude(self.kv_getter(), self.version)
        i = html.lower().find('<head>')
        html = (html[:i + 6] + pre + html[i + 6:]) if i >= 0 else pre + html
        return html.encode('utf-8')

    def start(self, allow_second=False):
        outer = self
        self.secondary = False

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body, ctype='text/html; charset=utf-8'):
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                host = (self.headers.get('Host') or '').rsplit(':', 1)[0].strip('[]').lower()
                if host not in ('127.0.0.1', 'localhost', '::1'):
                    self._send(403, b'403', 'text/plain')
                    return
                path = self.path.split('?', 1)[0]
                if path in ('/', '/index.html'):
                    try:
                        self._send(200, outer.page())
                    except Exception as e:  # noqa: BLE001
                        self._send(500, f'Không đọc được file giao diện: {e}'.encode('utf-8'), 'text/plain; charset=utf-8')
                elif path == '/mhh-ping':
                    self._send(200, ('mhh' + (' ' + outer.version if outer.version else '')).encode('utf-8'), 'text/plain')
                else:
                    self._send(404, b'404', 'text/plain')

        try:
            self.httpd = ThreadingHTTPServer(('127.0.0.1', self.port), H)
        except OSError:
            if self.ping(self.port) and not allow_second:
                raise AlreadyRunning()
            self.secondary = True
            self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    @staticmethod
    def running_version(port) -> str:
        """Số bản của Vini3D đang chạy ở cổng này ('' nếu bản cũ không báo hoặc không có.)"""
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/mhh-ping', timeout=1.5) as r:
                t = r.read().decode('utf-8', 'replace')
                return t[4:].strip() if t.startswith('mhh ') else ''
        except Exception:
            return ''

    @staticmethod
    def ping(port) -> bool:
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/mhh-ping', timeout=1.5) as r:
                return r.read().startswith(b'mhh')
        except Exception:
            return False

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
