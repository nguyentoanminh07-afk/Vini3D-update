"""Vini3D: trao đổi nét với AutoCAD LT qua thư mục chung, và kiểm tra / tải bản cập nhật từ GitHub.

Trao đổi nét: AutoCAD LT không có COM nhưng có AutoLISP. File vini3d.lsp (lệnh V3 và V3IN) đọc ghi file trong thư mục trao đổi:
  from_cad.dxf  AutoCAD → Vini3D (V3 ghi, Vini3D đọc)
  to_cad.txt    Vini3D → AutoCAD (Vini3D ghi, V3IN đọc); mỗi dòng ngăn bằng ký tự TAB:
                L lớp x1 y1 x2 y2 | C lớp cx cy r | A lớp cx cy r góc0 góc1 | T lớp x y cao xoay chữ
Cập nhật: đọc bản phát hành mới nhất của kho GitHub, tải file Setup, chạy trình cài.
Không import webview ở đây để kiểm tra được ngoài Windows.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

REPO = 'nguyentoanminh07-afk/Vini3D-update'
ALLOWED_HOSTS = ('github.com', 'api.github.com', 'objects.githubusercontent.com', 'release-assets.githubusercontent.com')
MAX_DXF = 30 * 1024 * 1024
LSP_NAME = 'vini3d.lsp'


def default_exchange_dir(store_dir: Path) -> Path:
    return Path(store_dir) / 'exchange'


def lsp_text(directory: str) -> str:
    src = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / LSP_NAME
    if not src.exists():
        src = Path(__file__).resolve().parent / LSP_NAME
    d = str(directory).replace('\\', '/').replace('"', '')
    return src.read_text(encoding='utf-8').replace('@@DIR@@', d)


def dxf_pairs(text: str):
    L = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    out = []
    for i in range(0, len(L) - 1, 2):
        try:
            c = int(L[i].strip())
        except ValueError:
            continue
        out.append((c, L[i + 1].strip()))
    return out


def _f(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _clean(s: str) -> str:
    return re.sub(r'[\t\r\n]+', ' ', s).strip()


def dxf_to_cad_txt(text: str) -> tuple:
    """DXF chữ (LINE, CIRCLE, ARC, TEXT như Vini3D xuất) → (nội dung to_cad.txt, số đối tượng)."""
    ents, cur, inent = [], None, False
    for c, v in dxf_pairs(text):
        if c == 0:
            if v == 'ENDSEC':
                inent, cur = False, None
            elif inent:
                cur = {'t': v, 'v': {}}
                ents.append(cur)
            continue
        if c == 2 and v == 'ENTITIES':
            inent = True
            continue
        if cur is not None and inent and c not in cur['v']:
            cur['v'][c] = v
    n = lambda x: f'{x:.4f}'.rstrip('0').rstrip('.') or '0'  # noqa: E731
    lines = []
    for e in ents:
        g = e['v']
        lay = _clean(g.get(8, '0')) or '0'
        if e['t'] == 'LINE':
            lines.append('\t'.join(['L', lay, n(_f(g.get(10))), n(_f(g.get(20))), n(_f(g.get(11))), n(_f(g.get(21)))]))
        elif e['t'] == 'CIRCLE':
            lines.append('\t'.join(['C', lay, n(_f(g.get(10))), n(_f(g.get(20))), n(_f(g.get(40)))]))
        elif e['t'] == 'ARC':
            lines.append('\t'.join(['A', lay, n(_f(g.get(10))), n(_f(g.get(20))), n(_f(g.get(40))), n(_f(g.get(50))), n(_f(g.get(51)))]))
        elif e['t'] == 'TEXT':
            lines.append('\t'.join(['T', lay, n(_f(g.get(10))), n(_f(g.get(20))), n(_f(g.get(40), 2.5)), n(_f(g.get(50))), _clean(g.get(1, ''))]))
    return '\n'.join(lines) + ('\n' if lines else ''), len(lines)


def count_entities(text: str) -> dict:
    cnt = {}
    inent = False
    for c, v in dxf_pairs(text):
        if c == 0:
            if v == 'ENDSEC':
                inent = False
            elif inent:
                cnt[v] = cnt.get(v, 0) + 1
        elif c == 2 and v == 'ENTITIES':
            inent = True
    return cnt


# ---------- cập nhật ----------
def _ver_tuple(s: str):
    s = re.sub(r'^[^\d]*', '', str(s or '')).strip()
    nums = re.findall(r'\d+', s.split(' ')[0])
    return tuple(int(x) for x in nums) or (0,)


def is_newer(remote: str, local: str) -> bool:
    a, b = _ver_tuple(remote), _ver_tuple(local)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def _host_ok(url: str) -> bool:
    m = re.match(r'^https://([^/:]+)(?::\d+)?/', url or '')
    return bool(m) and (m.group(1) in ALLOWED_HOSTS or m.group(1).endswith('.githubusercontent.com'))


def _get(url, timeout=12, accept='application/vnd.github+json'):
    if not _host_ok(url):
        raise ValueError('Địa chỉ cập nhật không hợp lệ.')
    req = urllib.request.Request(url, headers={'User-Agent': 'Vini3D-updater', 'Accept': accept})
    return urllib.request.urlopen(req, timeout=timeout)


def latest_release(opener=None):
    """Trả dict {'version','notes','url','name','size'} của bản phát hành mới nhất, hoặc None nếu chưa có."""
    url = f'https://api.github.com/repos/{REPO}/releases/latest'
    try:
        with (opener or _get)(url) as r:
            data = json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    asset = None
    for a in data.get('assets') or []:
        if re.search(r'(?i)setup.*\.exe$|\.exe$', a.get('name', '')):
            asset = a
            if re.search(r'(?i)setup', a.get('name', '')):
                break
    return {'version': str(data.get('tag_name') or '').lstrip('vV'), 'notes': data.get('body') or '',
            'url': (asset or {}).get('browser_download_url', ''), 'name': (asset or {}).get('name', ''),
            'size': (asset or {}).get('size', 0)}


def download(url: str, name: str, max_bytes=400 * 1024 * 1024) -> Path:
    if not _host_ok(url):
        raise ValueError('Địa chỉ tải không hợp lệ.')
    if not re.fullmatch(r'[\w.\- ]+\.exe', name or ''):
        raise ValueError('Tên file cài đặt không hợp lệ.')
    dst = Path(tempfile.mkdtemp(prefix='vini3d-upd-')) / name
    total = 0
    with _get(url, timeout=30, accept='application/octet-stream') as r, open(dst, 'wb') as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            total += len(b)
            if total > max_bytes:
                raise ValueError('File cập nhật lớn bất thường nên đã dừng tải.')
            f.write(b)
    if total < 1 << 20:
        raise ValueError('File cập nhật tải về quá nhỏ, có thể bị lỗi mạng.')
    return dst


def run_installer(path: Path):
    if os.name != 'nt':
        raise ValueError('Cài đặt tự động chỉ dùng trên Windows.')
    subprocess.Popen([str(path), '/SILENT', '/CLOSEAPPLICATIONS', '/RESTARTAPPLICATIONS'], close_fds=True)  # noqa: S603
