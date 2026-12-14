"""Các hàm Python mà giao diện (JavaScript) gọi được qua pywebview: window.pywebview.api.<tên>().

Quy ước: hàm công khai luôn trả dict có khoá 'ok'. Lỗi trả {'ok': False, 'msg': '...'} và ghi vào errors.log.
Mọi thuộc tính bên trong bắt đầu bằng dấu gạch dưới để pywebview không đưa ra giao diện.
Không import webview ở mức module để kiểm tra được ngoài Windows.
"""
import base64
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback
from functools import wraps
from pathlib import Path

import mhh_dxf
import mhh_exchange
from mhh_store import Store, atomic_write, safe_name

MAX_OPEN_BYTES = 200 * 1024 * 1024
TYPE_BY_EXT = {
    '.dxf': 'DXF (*.dxf)', '.json': 'File bản vẽ (*.json)', '.png': 'Ảnh PNG (*.png)', '.svg': 'SVG (*.svg)',
    '.pdf': 'PDF (*.pdf)', '.csv': 'CSV (*.csv)', '.txt': 'Văn bản (*.txt)', '.html': 'HTML (*.html)',
}


def _guard(fn):
    @wraps(fn)
    def w(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except mhh_dxf.DxfError as e:
            return {'ok': False, 'msg': str(e)}
        except Exception as e:  # noqa: BLE001 - mọi lỗi đều phải về giao diện dưới dạng thông báo
            self._store.log({'k': 'python', 'm': f'{fn.__name__}: {e!r}', 'tb': traceback.format_exc()[-500:]})
            return {'ok': False, 'msg': f'{type(e).__name__}: {e}'}
    return w


class Api:
    def __init__(self, store: Store, version: str = '', dialogs=None):
        self._store = store
        self._ver = version
        self._win = None
        self._dialogs = dialogs        # chỉ dùng khi kiểm tra tự động
        self._allowed = set()          # đường dẫn đã chọn qua hộp thoại, được phép đọc
        self._xseen = None             # thời điểm sửa của from_cad.dxf đã nhận
        self._upd = None               # bản cập nhật tìm thấy
        self._opener = None            # chỉ dùng khi kiểm tra tự động
        self._instance = ''             # '' = cửa sổ đầu tiên

    # ---------- nội bộ ----------
    def _bind(self, window):
        self._win = window

    def _dlg(self, kind, directory='', name='', types=()):
        if self._dialogs:
            return self._dialogs(kind, directory, name, types) or ''
        import webview
        FD = getattr(webview, 'FileDialog', None)
        if FD is not None:
            t = {'open': FD.OPEN, 'save': FD.SAVE, 'folder': FD.FOLDER}[kind]
        else:  # pywebview cũ
            t = {'open': webview.OPEN_DIALOG, 'save': webview.SAVE_DIALOG, 'folder': webview.FOLDER_DIALOG}[kind]
        r = self._win.create_file_dialog(t, directory=directory or '', save_filename=name or '', file_types=tuple(types))
        if not r:
            return ''
        return r if isinstance(r, str) else str(r[0])

    def _work(self) -> Path:
        w = self._store.cfg.get('workDir') or ''
        if not w:
            raise ValueError('Chưa chọn thư mục làm việc.')
        p = Path(w)
        if not p.is_dir():
            raise ValueError(f'Không thấy thư mục "{w}". Ổ mạng hoặc Synology Drive chưa kết nối?')
        return p

    # ---------- thông tin ----------
    @_guard
    def info(self):
        s = self._store
        notes, s.notes = list(s.notes), []
        return {'ok': True, 'ver': self._ver, 'native': True, 'dataDir': str(s.dir),
                'workDir': s.cfg.get('workDir') or '', 'askedWork': bool(s.cfg.get('askedWork')),
                'platform': platform.platform(), 'python': sys.version.split()[0], 'notes': notes}

    # ---------- bản sao localStorage ----------
    @_guard
    def kv_save(self, changes):
        self._store.kv_apply(changes)
        self._store.backup_kv()
        return {'ok': True}

    # ---------- thư mục làm việc ----------
    @_guard
    def work_dir_set(self):
        cur = self._store.cfg.get('workDir') or ''
        p = self._dlg('folder', cur)
        if not p:
            return {'ok': False, 'cancel': True, 'msg': ''}
        d = Path(p)
        if not d.is_dir():
            return {'ok': False, 'msg': 'Thư mục không tồn tại.'}
        probe = d / '.mhh-test.tmp'
        try:
            probe.write_text('x', encoding='utf-8')
            probe.unlink()
        except OSError as e:
            return {'ok': False, 'msg': f'Không ghi được vào thư mục này: {e}'}
        self._store.cfg_set(workDir=str(d), askedWork=True)
        return {'ok': True, 'path': str(d)}

    @_guard
    def mark_asked(self):
        self._store.cfg_set(askedWork=True)
        return {'ok': True}

    @_guard
    def work_save(self, name, text):
        d = self._work()
        fn = safe_name(name) + '.mhh.json'
        target = d / fn
        if target.exists():
            try:
                shutil.copyfile(target, d / (fn + '.bak'))      # giữ lại bản trước đó
            except OSError:
                pass
        atomic_write(target, text)
        return {'ok': True, 'path': str(target), 'file': fn}

    @_guard
    def work_list(self):
        d = self._work()
        out = []
        for p in d.glob('*.mhh.json'):
            try:
                st = p.stat()
            except OSError:
                continue
            out.append({'file': p.name, 'name': p.name[:-len('.mhh.json')], 'mtime': st.st_mtime, 'size': st.st_size})
        out.sort(key=lambda r: r['mtime'], reverse=True)
        return {'ok': True, 'dir': str(d), 'files': out[:300]}

    @_guard
    def work_read(self, file):
        d = self._work()
        p = d / Path(str(file)).name
        if p.parent != d or not p.is_file():
            return {'ok': False, 'msg': 'Không thấy file này trong thư mục làm việc.'}
        if p.stat().st_size > MAX_OPEN_BYTES:
            return {'ok': False, 'msg': 'File quá lớn.'}
        return {'ok': True, 'name': p.name, 'text': p.read_text(encoding='utf-8')}

    @_guard
    def open_json(self):
        start = self._store.cfg.get('workDir') or self._store.cfg.get('lastDir') or ''
        p = self._dlg('open', start, '', ('File bản vẽ (*.json)', 'Tất cả (*.*)'))
        if not p:
            return {'ok': False, 'cancel': True, 'msg': ''}
        f = Path(p)
        if f.stat().st_size > MAX_OPEN_BYTES:
            return {'ok': False, 'msg': 'File quá lớn.'}
        self._store.cfg_set(lastDir=str(f.parent))
        return {'ok': True, 'name': f.name, 'text': f.read_text(encoding='utf-8')}

    # ---------- lưu file xuất (DXF, ảnh, ...) bằng hộp thoại của Windows ----------
    @_guard
    def save_as(self, name, b64):
        data = base64.b64decode(b64 or '')
        ext = Path(str(name)).suffix.lower()
        types = ((TYPE_BY_EXT[ext],) if ext in TYPE_BY_EXT else ()) + ('Tất cả (*.*)',)
        start = self._store.cfg.get('lastDir') or self._store.cfg.get('workDir') or ''
        p = self._dlg('save', start, str(name), types)
        if not p:
            return {'ok': False, 'cancel': True, 'msg': ''}
        atomic_write(p, data)
        self._store.cfg_set(lastDir=str(Path(p).parent))
        return {'ok': True, 'path': p}

    # ---------- DXF ----------
    @_guard
    def dxf_pick(self):
        start = self._store.cfg.get('lastDxfDir') or self._store.cfg.get('workDir') or ''
        p = self._dlg('open', start, '', ('File DXF (*.dxf)', 'Tất cả (*.*)'))
        if not p:
            return {'ok': False, 'cancel': True, 'msg': ''}
        self._allowed.add(os.path.normcase(os.path.abspath(p)))
        self._store.cfg_set(lastDxfDir=str(Path(p).parent))
        return {'ok': True, 'path': p, 'name': Path(p).name}

    @_guard
    def dxf_read(self, path, scale=None, layers_off=None):
        key = os.path.normcase(os.path.abspath(str(path)))
        if key not in self._allowed:
            return {'ok': False, 'msg': 'Hãy chọn file bằng nút "Tạo từ file DXF…".'}
        return mhh_dxf.read_dxf(path, scale, layers_off)

    # ---------- tự lưu ----------
    @_guard
    def autosave(self, name, text):
        return {'ok': True, 'file': self._store.autosave(name, text)}

    @_guard
    def autosave_list(self):
        return {'ok': True, 'files': self._store.autosave_list()}

    @_guard
    def autosave_read(self, file):
        return {'ok': True, 'text': self._store.autosave_read(file)}

    # ---------- lỗi ----------
    @_guard
    def log_error(self, entry):
        self._store.log(entry)
        return {'ok': True}

    @_guard
    def report(self, extra=''):
        s = self._store
        lines = [
            f'Ứng dụng: Vini3D {self._ver}',
            f'Hệ điều hành: {platform.platform()} · Python {sys.version.split()[0]}',
            f'Thư mục dữ liệu: {s.dir}',
            f'Thư mục làm việc: {s.cfg.get("workDir") or "(chưa chọn)"}',
        ]
        try:
            from importlib.metadata import version
            lines.append(f'pywebview: {version("pywebview")}')
        except Exception:
            lines.append('pywebview: (chưa cài)')
        tail = s.log_tail(25)
        lines.append(f'Nhật ký lỗi phía Python ({len(tail)} dòng cuối):' if tail else 'Nhật ký lỗi phía Python: trống')
        lines += tail
        return {'ok': True, 'text': '\n'.join(lines)}

    @_guard
    def open_folder(self, which):
        p = self._store.dir if which == 'data' else self._work() if which == 'work' else None
        if p is None:
            return {'ok': False, 'msg': 'Không rõ thư mục.'}
        if os.environ.get('MHH_NO_OPEN'):
            return {'ok': True, 'path': str(p)}
        if os.name == 'nt':
            os.startfile(str(p))  # noqa: S606 - mở thư mục do chính ứng dụng quản lý
        else:
            subprocess.Popen(['xdg-open', str(p)])
        return {'ok': True, 'path': str(p)}

    # ---------- trao đổi với AutoCAD LT ----------
    def _xdir(self) -> Path:
        d = self._store.cfg.get('exchangeDir') or ''
        p = Path(d) if d else mhh_exchange.default_exchange_dir(self._store.dir)
        p.mkdir(parents=True, exist_ok=True)
        return p

    @_guard
    def exchange_info(self):
        return {'ok': True, 'dir': str(self._xdir())}

    @_guard
    def exchange_pick(self):
        cur = str(self._xdir())
        d = self._dlg('folder', directory=cur)
        if not d:
            return {'ok': True, 'dir': ''}
        p = Path(d)
        if not p.is_dir():
            return {'ok': False, 'msg': 'Thư mục không tồn tại.'}
        self._store.cfg_set(exchangeDir=str(p))
        self._xseen = None
        return {'ok': True, 'dir': str(p)}

    @_guard
    def exchange_open(self):
        p = self._xdir()
        if os.environ.get('MHH_NO_OPEN'):
            return {'ok': True, 'path': str(p)}
        if os.name == 'nt':
            os.startfile(str(p))  # noqa: S606
        else:
            subprocess.Popen(['xdg-open', str(p)])
        return {'ok': True, 'path': str(p)}

    @_guard
    def exchange_save_lsp(self):
        d = self._xdir()
        dst = d / mhh_exchange.LSP_NAME
        atomic_write(dst, mhh_exchange.lsp_text(str(d)))
        return {'ok': True, 'path': str(dst)}

    @_guard
    def exchange_poll(self):
        """Giao diện hỏi mỗi vài giây: có file from_cad.dxf mới không?"""
        f = self._xdir() / 'from_cad.dxf'
        if not f.exists():
            return {'ok': True, 'item': None}
        m = f.stat().st_mtime_ns
        if self._xseen is None:                       # lần hỏi đầu: bỏ qua file cũ có sẵn
            self._xseen = m
            return {'ok': True, 'item': None}
        if m == self._xseen:
            return {'ok': True, 'item': None}
        if f.stat().st_size > mhh_exchange.MAX_DXF:
            self._xseen = m
            return {'ok': False, 'msg': 'File từ AutoCAD quá lớn.'}
        time.sleep(0.15)                              # chờ AutoCAD ghi xong
        text = f.read_text(encoding='utf-8', errors='replace')
        if not text.rstrip().endswith('EOF'):
            return {'ok': True, 'item': None}         # chưa ghi xong, hỏi lại lần sau
        self._xseen = m
        cnt = mhh_exchange.count_entities(text)
        return {'ok': True, 'item': {'name': 'AutoCAD.dxf', 'text': text, 'count': sum(cnt.values()), 'kinds': cnt}}

    @_guard
    def exchange_take(self):
        """Nút "Lấy từ CAD": đọc file from_cad.dxf mới nhất (không cần là file mới hơn lần trước)."""
        f = self._xdir() / 'from_cad.dxf'
        if not f.exists():
            return {'ok': False, 'msg': 'Chưa có dữ liệu từ AutoCAD. Trong AutoCAD gõ V3, chọn nét hoặc block rồi Enter, sau đó bấm lại nút này.'}
        if f.stat().st_size > mhh_exchange.MAX_DXF:
            return {'ok': False, 'msg': 'File từ AutoCAD quá lớn. Chỉ chọn phần cần dùng rồi gõ V3 lại.'}
        text = f.read_text(encoding='utf-8', errors='replace')
        if not text.rstrip().endswith('EOF'):
            return {'ok': False, 'msg': 'AutoCAD chưa ghi xong file. Đợi một chút rồi bấm lại.'}
        self._xseen = f.stat().st_mtime_ns
        cnt = mhh_exchange.count_entities(text)
        if not sum(cnt.values()):
            return {'ok': False, 'msg': 'File từ AutoCAD không có nét nào đọc được.'}
        return {'ok': True, 'item': {'name': 'AutoCAD.dxf', 'text': text, 'count': sum(cnt.values()), 'kinds': cnt}}

    @_guard
    def exchange_send(self, dxf_text):
        txt, n = mhh_exchange.dxf_to_cad_txt(str(dxf_text or ''))
        if not n:
            return {'ok': False, 'msg': 'Không có nét nào để gửi.'}
        d = self._xdir()
        atomic_write(d / 'to_cad.txt', txt)
        if not (d / mhh_exchange.LSP_NAME).exists():
            atomic_write(d / mhh_exchange.LSP_NAME, mhh_exchange.lsp_text(str(d)))
        return {'ok': True, 'count': n, 'dir': str(d)}

    # ---------- cập nhật từ GitHub ----------
    @_guard
    def check_update(self):
        try:
            r = mhh_exchange.latest_release(self._opener)
        except Exception as e:  # noqa: BLE001
            return {'ok': False, 'msg': 'Không kết nối được tới GitHub: ' + str(e)[:120]}
        if not r:
            return {'ok': True, 'newer': False, 'version': '', 'notes': ''}
        newer = mhh_exchange.is_newer(r['version'], self._ver) and bool(r['url'])
        self._upd = r if newer else None
        return {'ok': True, 'newer': newer, 'version': r['version'], 'notes': r['notes']}

    @_guard
    def install_update(self):
        if not self._upd:
            return {'ok': False, 'msg': 'Chưa kiểm tra cập nhật hoặc không có bản mới.'}
        path = mhh_exchange.download(self._upd['url'], self._upd['name'])
        if os.environ.get('MHH_NO_OPEN'):
            return {'ok': True, 'path': str(path)}
        mhh_exchange.run_installer(path)
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:  # noqa: BLE001
                pass
        return {'ok': True, 'path': str(path)}
