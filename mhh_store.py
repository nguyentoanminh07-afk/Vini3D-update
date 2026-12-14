"""Lưu trữ cho ứng dụng Vini3D (tên cũ: 3D Tool, Mô hình hình học).

- Thư mục dữ liệu: %APPDATA%\\Vini3D (Windows) hoặc ~/.vini3d; lần chạy đầu tự chép dữ liệu từ thư mục tên cũ 3D-Tool hoặc Mo-hinh-hinh-hoc
- kv.json: bản sao toàn bộ localStorage của giao diện (thư viện, ghim góc nhìn, trang đang làm...)
- config.json: thư mục làm việc và vài cờ nhỏ
- backup/: các bản sao lưu kv.json theo giờ
- autosave/: bản tự lưu của trang đang vẽ
- errors.log: nhật ký lỗi

Không import webview ở đây để kiểm tra được ngoài Windows.
"""
import json
import os
import re
import threading
import time
from pathlib import Path

APP_NAME = 'Vini3D'
OLD_NAME = 'Mo-hinh-hinh-hoc'
OLD_NAME2 = '3D-Tool'
MAX_KV_BYTES = 200 * 1024 * 1024
KEEP_BACKUPS = 12
KEEP_AUTOSAVES = 10
LOG_LIMIT = 512 * 1024


def _migrate_old(old: Path, new: Path) -> bool:
    """Chép dữ liệu của bản cũ (tên Mo-hinh-hinh-hoc) sang thư mục mới, giữ nguyên bản cũ.
    Chỉ chạy khi thư mục mới còn trống. Bỏ qua thư mục webview (sẽ tự dựng lại từ kv.json)."""
    import shutil
    try:
        if not old.is_dir() or old.resolve() == new.resolve():
            return False
        if (new / 'kv.json').exists() or (new / 'config.json').exists():
            return False
        if not ((old / 'kv.json').exists() or (old / 'config.json').exists()):
            return False
        for name in ('kv.json', 'config.json'):
            if (old / name).exists():
                shutil.copy2(old / name, new / name)
        for sub in ('backup', 'autosave'):
            if (old / sub).is_dir():
                shutil.copytree(old / sub, new / sub, dirs_exist_ok=True)
        atomic_write(new / 'migrated-from.txt', f'Chép từ {old} lúc {time.strftime("%Y-%m-%d %H:%M:%S")}. Thư mục cũ vẫn còn nguyên, xóa được khi đã yên tâm.\n')
        return True
    except Exception:
        return False


def data_dir() -> Path:
    env = os.environ.get('MHH_DATA')
    old = None
    old2 = None
    if env:
        p = Path(env)
    elif os.name == 'nt':
        base = os.environ.get('APPDATA') or str(Path.home() / 'AppData' / 'Roaming')
        p = Path(base) / APP_NAME
        old = Path(base) / OLD_NAME2     # bản 3D Tool gần nhất, ưu tiên
        old2 = Path(base) / OLD_NAME
    else:
        p = Path.home() / '.vini3d'
        old = Path.home() / '.3d-tool'
        old2 = Path.home() / '.mo-hinh-hinh-hoc'
    p.mkdir(parents=True, exist_ok=True)
    for o in (old, old2):
        if o is not None and _migrate_old(o, p):
            break
    return p


def atomic_write(path, data) -> None:
    """Ghi qua file tạm rồi đổi tên, để mất điện giữa chừng cũng không hỏng file cũ."""
    path = Path(path)
    if isinstance(data, str):
        data = data.encode('utf-8')
    tmp = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        _atomic_write_tmp(tmp, path, data)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _atomic_write_tmp(tmp, path, data) -> None:
    with open(tmp, 'wb') as f:
        f.write(data)
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


_WIN_RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {f'COM{i}' for i in range(1, 10)} | {f'LPT{i}' for i in range(1, 10)}


def safe_name(name: str, default: str = 'Ban-ve') -> str:
    """Tên file an toàn: chỉ chữ (mọi ngôn ngữ), số, khoảng trắng và . _ -"""
    s = ''.join(ch if (ch.isalnum() or ch in ' ._-') else ' ' for ch in str(name or ''))
    s = re.sub(r'\s+', ' ', s).strip(' .')
    s = s[:80].strip(' .')
    if s.upper() in _WIN_RESERVED:
        s += '_'
    return s or default


def stamp() -> str:
    return time.strftime('%Y%m%d-%H%M%S')


class Store:
    def __init__(self, folder=None, instance=''):
        self.dir = Path(folder) if folder else data_dir()
        self.instance = instance
        self.dir.mkdir(parents=True, exist_ok=True)
        self.kv_path = self.dir / 'kv.json'
        self.cfg_path = self.dir / 'config.json'
        self.backup_dir = self.dir / 'backup'
        self.auto_dir = self.dir / 'autosave' / instance if instance else self.dir / 'autosave'
        self.log_path = self.dir / 'errors.log'
        self.lock = threading.RLock()
        self.kv = {}
        self.cfg = {}
        self.last_backup = 0.0
        self.notes = []          # thông báo khởi động (ví dụ phải khôi phục từ bản sao lưu)
        self._load_cfg()
        self._load_kv()

    # ---------- cấu hình ----------
    def _load_cfg(self):
        try:
            self.cfg = json.loads(self.cfg_path.read_text(encoding='utf-8'))
            if not isinstance(self.cfg, dict):
                self.cfg = {}
        except FileNotFoundError:
            self.cfg = {}
        except Exception:
            self.cfg = {}
            self.notes.append('config.json bị hỏng nên đã đặt lại.')

    def cfg_set(self, **kw):
        with self.lock:
            self.cfg.update(kw)
            atomic_write(self.cfg_path, json.dumps(self.cfg, ensure_ascii=False, indent=1))

    # ---------- bản sao localStorage ----------
    def _load_kv(self):
        try:
            raw = self.kv_path.read_text(encoding='utf-8')
        except FileNotFoundError:
            self.kv = {}
            return
        except Exception as e:
            self.notes.append(f'Không đọc được kv.json: {e}')
            raw = None
        if raw is not None:
            try:
                d = json.loads(raw)
                if isinstance(d, dict):
                    self.kv = {str(k): str(v) for k, v in d.items() if isinstance(v, str)}
                    return
            except Exception:
                pass
            # file hỏng: giữ lại để xem, rồi lấy bản sao lưu mới nhất
            try:
                os.replace(self.kv_path, self.dir / f'kv.hong-{stamp()}.json')
            except OSError:
                pass
        self.kv = {}
        for p in sorted(self.backup_dir.glob('kv-*.json'), reverse=True):
            try:
                d = json.loads(p.read_text(encoding='utf-8'))
                if isinstance(d, dict):
                    self.kv = {str(k): str(v) for k, v in d.items() if isinstance(v, str)}
                    self.notes.append(f'kv.json hỏng, đã khôi phục từ bản sao lưu {p.name}.')
                    break
            except Exception:
                continue

    def kv_apply(self, changes: dict) -> None:
        if not isinstance(changes, dict):
            raise ValueError('changes phải là dict')
        with self.lock:
            new = dict(self.kv)
            for k, v in changes.items():
                k = str(k)
                if v is None:
                    new.pop(k, None)
                elif isinstance(v, str):
                    new[k] = v
            size = sum(len(k) + len(v) for k, v in new.items())
            if size > MAX_KV_BYTES:
                raise ValueError('Dữ liệu vượt quá giới hạn')
            atomic_write(self.kv_path, json.dumps(new, ensure_ascii=False))
            self.kv = new

    def kv_snapshot(self) -> dict:
        with self.lock:
            return dict(self.kv)

    # ---------- sao lưu ----------
    def backup_kv(self, force=False) -> str:
        """Sao lưu kv.json tối đa mỗi giờ một bản; giữ KEEP_BACKUPS bản mới nhất."""
        with self.lock:
            if not self.kv:
                return ''
            if not force and time.time() - self.last_backup < 3600:
                return ''
            self.backup_dir.mkdir(exist_ok=True)
            p = self.backup_dir / f'kv-{stamp()}.json'
            atomic_write(p, json.dumps(self.kv, ensure_ascii=False))
            self.last_backup = time.time()
            old = sorted(self.backup_dir.glob('kv-*.json'))
            for q in old[:-KEEP_BACKUPS]:
                try:
                    q.unlink()
                except OSError:
                    pass
            return p.name

    # ---------- tự lưu trang đang vẽ ----------
    def autosave(self, name: str, text: str) -> str:
        with self.lock:
            self.auto_dir.mkdir(parents=True, exist_ok=True)
            fn = f'{safe_name(name, "Chua-dat-ten")}__{stamp()}.mhh.json'
            atomic_write(self.auto_dir / fn, text)
            files = sorted(self.auto_dir.glob('*.mhh.json'), key=lambda p: p.stat().st_mtime)
            for q in files[:-KEEP_AUTOSAVES]:
                try:
                    q.unlink()
                except OSError:
                    pass
            return fn

    def autosave_list(self):
        out = []
        if self.auto_dir.is_dir():
            for p in sorted(self.auto_dir.glob('*.mhh.json'), key=lambda p: p.stat().st_mtime, reverse=True):
                st = p.stat()
                out.append({'file': p.name, 'name': p.name.split('__')[0], 'mtime': st.st_mtime, 'size': st.st_size})
        return out

    def autosave_read(self, fn: str) -> str:
        p = self.auto_dir / Path(fn).name          # chỉ lấy tên, không cho đi ra ngoài thư mục
        if p.parent != self.auto_dir or not p.is_file():
            raise FileNotFoundError('Không có bản tự lưu này')
        return p.read_text(encoding='utf-8')

    # ---------- nhật ký lỗi ----------
    def log(self, entry) -> None:
        with self.lock:
            try:
                if self.log_path.exists() and self.log_path.stat().st_size > LOG_LIMIT:
                    os.replace(self.log_path, self.dir / 'errors.old.log')
                rec = {'t': time.strftime('%Y-%m-%d %H:%M:%S')}
                if isinstance(entry, dict):
                    rec.update({str(k): (v if isinstance(v, (int, float, bool)) or v is None else str(v)[:600])
                                for k, v in entry.items()})
                else:
                    rec['m'] = str(entry)[:600]
                with open(self.log_path, 'a', encoding='utf-8') as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + '\n')
            except OSError:
                pass

    def log_tail(self, n=25) -> list:
        try:
            lines = self.log_path.read_text(encoding='utf-8').splitlines()
        except Exception:
            return []
        return lines[-n:]
