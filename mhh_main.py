"""Vini3D - ứng dụng cửa sổ riêng (WebView2), tên cũ 3D Tool / Mô hình hình học.

Chạy:   python mhh_main.py
Mở được nhiều cửa sổ song song (cửa sổ sau dùng cổng ngẫu nhiên và thư mục tự lưu riêng).
"""
import os
import re
import sys
import traceback
from pathlib import Path

HERE = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
HTML = HERE / 'mhh_html' / 'Vini3D.html'
ICON = HERE / 'vini3d.ico'
TITLE = 'Vini3D'


def _msgbox(title, text):
    if os.name == 'nt':
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
            return
        except Exception:
            pass
    print(f'[{title}] {text}', file=sys.stderr)


def app_version(html_path=HTML) -> str:
    try:
        m = re.search(r"const APP_VER='([^']+)'", Path(html_path).read_text(encoding='utf-8'))
        return m.group(1) if m else ''
    except OSError:
        return ''


def create_window(webview, store=None, html_path=HTML, title=TITLE, width=1480, height=920, allow_second=False):
    """Tạo máy chủ cục bộ, Api và cửa sổ. Chưa chạy vòng lặp giao diện (gọi webview.start sau).
    allow_second=True: nếu đã có cửa sổ khác đang mở thì chạy thêm một cửa sổ nữa (cổng ngẫu nhiên)."""
    import mhh_api
    import mhh_server
    from mhh_store import Store
    ver = app_version(html_path)
    store = store or Store()
    server = mhh_server.Server(html_path, store.kv_snapshot, ver)
    server.start(allow_second=allow_second)
    if server.secondary:
        # cửa sổ thứ hai: thư mục tự lưu riêng để hai cửa sổ không ghi đè lẫn nhau
        inst = f'cua-so-{os.getpid()}'
        store = Store(store.dir, instance=inst)
        server.kv_getter = store.kv_snapshot
        title = f'{title} (cửa sổ {os.getpid() % 1000})'
    api = mhh_api.Api(store, ver)
    api._instance = store.instance
    win = webview.create_window(title, server.url, js_api=api, width=width, height=height,
                                min_size=(1000, 640), text_select=True)
    api._bind(win)
    win._vini_title = title
    return win, server, api


def set_app_id():
    """Windows: nhóm thanh tác vụ riêng cho Vini3D (không gộp với python.exe) để hiện đúng icon."""
    if os.name != 'nt':
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('ToanNguyen.Vini3D.App')
    except Exception:
        pass


def apply_window_icon(title, ico_path=ICON):
    """Windows: đặt icon cho cửa sổ (góc trên trái và thanh tác vụ) từ file .ico. Gọi sau khi cửa sổ đã hiện."""
    if os.name != 'nt' or not Path(ico_path).exists():
        return False
    try:
        import ctypes
        import time
        u = ctypes.windll.user32
        hwnd = 0
        for _ in range(40):
            hwnd = u.FindWindowW(None, title)
            if hwnd:
                break
            time.sleep(0.25)
        if not hwnd:
            return False
        for size, kind in ((16, 0), (32, 1)):            # ICON_SMALL, ICON_BIG
            h = u.LoadImageW(None, str(ico_path), 1, size, size, 0x10)   # IMAGE_ICON, LR_LOADFROMFILE
            if h:
                u.SendMessageW(hwnd, 0x80, kind, h)         # WM_SETICON
        return True
    except Exception:
        return False


def main():
    try:
        import webview
        import ezdxf  # noqa: F401 - kiểm tra có đủ thư viện trước khi mở cửa sổ
        import mhh_server
        from mhh_store import Store
    except ImportError as e:
        _msgbox(TITLE, f'Chưa cài đủ thư viện ({e.name or e}). Hãy chạy Cai-dat-lan-dau.bat trước.')
        return 1
    set_app_id()
    store = Store()
    try:
        store.backup_kv(force=True)
    except Exception:
        pass
    try:
        win, server, api = create_window(webview, store, allow_second=True)
    except Exception as e:
        store.log({'k': 'start', 'm': repr(e), 'tb': traceback.format_exc()[-600:]})
        _msgbox(TITLE, f'Không mở được ứng dụng:\n{e}\n\nChi tiết nằm trong {store.log_path}')
        return 1
    gui = 'edgechromium' if os.name == 'nt' else None
    try:
        import threading
        cb = (lambda: threading.Thread(target=apply_window_icon, args=(win._vini_title,), daemon=True).start())
        webview.start(cb, gui=gui, private_mode=False, storage_path=str(store.dir / 'webview'),
                      debug=bool(os.environ.get('MHH_DEBUG')))
    except Exception as e:
        store.log({'k': 'webview', 'm': repr(e), 'tb': traceback.format_exc()[-600:]})
        _msgbox(TITLE, 'Không khởi động được WebView2.\n\n'
                       'Windows 11 có sẵn WebView2. Windows 10 cần cài "Microsoft Edge WebView2 Runtime" '
                       '(bản Evergreen, tải miễn phí từ Microsoft).\n\n'
                       f'Lỗi: {e}\nChi tiết nằm trong {store.log_path}')
        return 1
    finally:
        server.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
