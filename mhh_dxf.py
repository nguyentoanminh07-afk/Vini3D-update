"""Đọc DXF bằng ezdxf cho giao diện "Tạo từ file DXF".

Đọc được: LINE, ARC, CIRCLE, ELLIPSE, LWPOLYLINE, POLYLINE 2D, SPLINE, HATCH (đường biên),
INSERT (block lồng nhau, mảng), DXF dạng chữ lẫn nhị phân, mọi mã trang tiếng Nhật (Shift-JIS) mà ezdxf nhận.

Kết quả là các nét và vòng kín đã đổi sang mm, cùng khuôn với bộ đọc trong giao diện (dxf.js):
  paths: [{pts:[[x,y]..], sm:[bool..]}]   nét hở, len(sm) = len(pts)-1
  loops: [{pts:[[x,y]..], sm:[bool..]}]   vòng kín (không lặp điểm đầu), len(sm) = len(pts)
sm[i] = cạnh từ điểm i tới điểm i+1 thuộc đường cong (để tô bóng mượt).
"""
import math
import re
from pathlib import Path

import ezdxf
from ezdxf import recover
from ezdxf.math import Bezier3P, Bezier4P
from ezdxf.path import Command, make_path

UNITS = {
    1: ('inch', 25.4), 2: ('feet', 304.8), 3: ('mile', 1609344.0), 4: ('mm', 1.0), 5: ('cm', 10.0),
    6: ('m', 1000.0), 7: ('km', 1e6), 9: ('mil', 0.0254), 10: ('yard', 914.4), 14: ('dm', 100.0),
}
GEOM = {'LINE', 'CIRCLE', 'ARC', 'ELLIPSE', 'LWPOLYLINE', 'POLYLINE', 'SPLINE', 'HATCH'}
NOT_READ = {'SOLID', 'TRACE', '3DFACE', 'MLINE', 'MPOLYGON', 'REGION', '3DSOLID', 'BODY', 'SURFACE', 'MESH'}
SOLID_LT = {'', 'CONTINUOUS', 'BYLAYER', 'BYBLOCK'}
NAME_OFF = re.compile(r'(?i)(dim|text|note|center|centre|hidden|hide|frame|border|title|hatch|phantom|axis)|寸法|文字|注記|中心|隠|枠|表題|ハッチ|軸')


class DxfError(Exception):
    pass


def _open(path: Path):
    with open(path, 'rb') as f:
        head = f.read(64)
    if head[:2] == b'AC' and head[2:4].isdigit():
        raise DxfError('Đây là file DWG, chưa đọc được. Trong CADSUPER hãy lưu thành DXF rồi chọn lại.')
    binary = head.startswith(b'AutoCAD Binary DXF')
    notes = []
    try:
        doc = ezdxf.readfile(str(path))
    except ezdxf.DXFStructureError:
        try:
            doc, aud = recover.readfile(str(path))
            notes.append('File DXF có lỗi cấu trúc, đã đọc phần còn dùng được.')
        except Exception as e:
            raise DxfError(f'Không đọc được file DXF: {e}')
    except ezdxf.DXFVersionError as e:
        raise DxfError(f'Phiên bản DXF này chưa đọc được ({e}). Hãy lưu lại ở bản DXF mới hơn (R12 trở lên).')
    except (OSError, UnicodeDecodeError) as e:
        if 'not a DXF file' in str(e):
            raise DxfError('Đây không phải file DXF hợp lệ (có thể là DWG hoặc file khác đổi đuôi). Hãy lưu lại thành DXF từ CADSUPER.')
        raise DxfError(f'Không mở được file: {e}')
    return doc, binary, notes


def _walk(entities, layer_ctx, depth, skipped):
    """Duyệt thực thể, mở các INSERT (block) tới 8 tầng."""
    for e in entities:
        try:
            t = e.dxftype()
        except Exception:
            continue
        if t == 'INSERT':
            if depth >= 8:
                skipped['INSERT quá sâu'] = skipped.get('INSERT quá sâu', 0) + 1
                continue
            try:
                multi = (e.dxf.get('row_count', 1) or 1) > 1 or (e.dxf.get('column_count', 1) or 1) > 1
                items = list(e.multi_insert()) if multi else [e]
                for ins in items:
                    kids = list(ins.virtual_entities())
                    yield from _walk(kids, e.dxf.get('layer', '0'), depth + 1, skipped)
            except Exception:
                skipped['INSERT lỗi'] = skipped.get('INSERT lỗi', 0) + 1
            continue
        yield e, layer_ctx


def _eff_layer(e, ctx):
    lay = e.dxf.get('layer', '0')
    return ctx if (lay == '0' and ctx) else lay


def _dash(doc, e, lay):
    lt = str(e.dxf.get('linetype', 'BYLAYER') or 'BYLAYER').upper()
    if lt in ('BYLAYER', 'BYBLOCK', ''):
        try:
            lt = str(doc.layers.get(lay).dxf.linetype).upper()
        except Exception:
            lt = 'CONTINUOUS'
    return lt not in SOLID_LT


def _flatten(path, sc):
    """Path của ezdxf → (điểm mm, cờ cong). Đoạn thẳng giữ nguyên, cung/đường cong chia nhỏ theo độ võng."""
    s = path.start
    pts = [(s.x * sc, s.y * sc)]
    sm = []
    cur = s
    for c in path.commands():
        t = c.type
        if t == Command.LINE_TO:
            pts.append((c.end.x * sc, c.end.y * sc))
            sm.append(False)
        elif t in (Command.CURVE3_TO, Command.CURVE4_TO):
            chord = cur.distance(c.end) * sc
            d_mm = min(0.05, max(0.005, chord * 0.002))
            if t == Command.CURVE4_TO:
                bz = Bezier4P((cur, c.ctrl1, c.ctrl2, c.end))
            else:
                bz = Bezier3P((cur, c.ctrl, c.end))
            for v in list(bz.flattening(d_mm / sc))[1:]:
                pts.append((v.x * sc, v.y * sc))
                sm.append(True)
        elif t == Command.MOVE_TO:
            continue
        cur = c.end
    return pts, sm


def _clean(pts, sm, closed):
    """Bỏ điểm trùng liên tiếp (cạnh dài 0), giữ cờ cong khớp với điểm."""
    out, osm = [pts[0]], []
    for i in range(1, len(pts)):
        p = pts[i]
        if abs(p[0] - out[-1][0]) < 1e-7 and abs(p[1] - out[-1][1]) < 1e-7:
            continue
        out.append(p)
        osm.append(sm[i - 1])
    if closed:
        # điểm cuối trùng điểm đầu thì bỏ, cờ cong của cạnh cuối vẫn giữ (cạnh cuối → điểm đầu)
        if len(out) > 1 and abs(out[-1][0] - out[0][0]) < 1e-7 and abs(out[-1][1] - out[0][1]) < 1e-7:
            out.pop()
        else:
            osm.append(False)
        # sau khi pop, len(osm) == len(out)
        osm = osm[:len(out)]
        while len(osm) < len(out):
            osm.append(False)
    return out, osm


def _area(pts):
    a = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        a += x1 * y2 - x2 * y1
    return a / 2


def _r4(v):
    return round(v, 4)


def _out(pts, sm):
    return {'pts': [[_r4(x), _r4(y)] for x, y in pts], 'sm': [bool(b) for b in sm]}


def read_dxf(path, scale=None, layers_off=None):
    """Đọc file DXF.

    scale: hệ số đổi sang mm; None = theo đơn vị trong file ($INSUNITS), không có thì coi là mm.
    layers_off: danh sách lớp bỏ qua; None = tự chọn (tắt lớp ẩn, nét đứt/tâm, lớp kích thước/chữ/khung).
    """
    p = Path(path)
    if not p.is_file():
        raise DxfError('Không tìm thấy file.')
    doc, binary, notes = _open(p)

    code = 0
    try:
        code = int(doc.header.get('$INSUNITS', 0) or 0)
    except Exception:
        code = 0
    units = None
    if code in UNITS:
        units = {'code': code, 'name': UNITS[code][0], 'factor': UNITS[code][1]}
    if scale is None:
        sc, scale_from = (units['factor'], 'file') if units else (1.0, 'default')
    else:
        sc, scale_from = float(scale), 'user'
    if not (sc > 0):
        sc = 1.0

    skipped, ignored = {}, 0
    items = []                     # (entity, layer, dash)
    stats = {}                     # layer -> [n, n_dash]
    for e, ctx in _walk(doc.modelspace(), None, 0, skipped):
        t = e.dxftype()
        if t in NOT_READ:
            skipped[t] = skipped.get(t, 0) + 1
            continue
        if t not in GEOM:
            ignored += 1
            continue
        if t == 'POLYLINE' and (e.is_3d_polyline or e.is_polygon_mesh or e.is_poly_face_mesh):
            skipped['POLYLINE3D'] = skipped.get('POLYLINE3D', 0) + 1
            continue
        lay = _eff_layer(e, ctx)
        d = _dash(doc, e, lay)
        st = stats.setdefault(lay, [0, 0])
        st[0] += 1
        st[1] += 1 if d else 0
        items.append((e, lay))

    # lớp: mặc định tắt lớp ẩn / nét đứt / tên kích thước, chữ, khung
    layers = []
    for lay, (n, nd) in sorted(stats.items(), key=lambda kv: (-kv[1][0], kv[0])):
        why = ''
        try:
            L = doc.layers.get(lay)
            if L.is_off() or L.is_frozen():
                why = 'lớp đang tắt'
        except Exception:
            pass
        if not why and nd == n:
            why = 'nét đứt/nét tâm'
        if not why and NAME_OFF.search(lay):
            why = 'tên lớp (kích thước, chữ, khung...)'
        layers.append({'n': lay, 'c': n, 'off': bool(why), 'why': why})
    if layers_off is None:
        if layers and all(l['off'] for l in layers):
            for l in layers:
                l['off'] = False
                l['why'] = ''
    else:
        offs = set(layers_off)
        for l in layers:
            l['off'] = l['n'] in offs
            l['why'] = ''
    off_set = {l['n'] for l in layers if l['off']}

    paths, loops, counts = [], [], {}
    seen_loops, seen_open = set(), set()
    for e, lay in items:
        if lay in off_set:
            continue
        t = e.dxftype()
        try:
            path = make_path(e)
        except Exception:
            skipped[t + ' lỗi'] = skipped.get(t + ' lỗi', 0) + 1
            continue
        counts[t] = counts.get(t, 0) + 1
        try:
            subs = list(path.sub_paths())
        except Exception:
            subs = [path]
        for sp in subs:
            if len(sp) == 0:
                continue
            pts, sm = _flatten(sp, sc)
            closed = bool(sp.is_closed)
            pts, sm = _clean(pts, sm, closed)
            if closed:
                if len(pts) < 3:
                    continue
                a = _area(pts)
                if abs(a) < 1e-9:
                    continue
                cx = sum(q[0] for q in pts) / len(pts)
                cy = sum(q[1] for q in pts) / len(pts)
                key = (round(abs(a), 1), round(cx, 1), round(cy, 1))
                if key in seen_loops:
                    continue
                seen_loops.add(key)
                loops.append(_out(pts, sm))
            else:
                if len(pts) < 2:
                    continue
                a, b = (round(pts[0][0], 3), round(pts[0][1], 3)), (round(pts[-1][0], 3), round(pts[-1][1], 3))
                key = (min(a, b), max(a, b), len(pts))
                if key in seen_open:
                    continue
                seen_open.add(key)
                paths.append(_out(pts, sm))

    if layers_off is None and off_set:
        notes.append('Đã tự tắt ' + str(len(off_set)) + ' lớp không phải đường bao: ' + ', '.join(sorted(off_set)[:6]) + ('…' if len(off_set) > 6 else '') + '. Có thể bật lại trong danh sách lớp.')
    return {
        'ok': True, 'name': p.name, 'dxfver': str(doc.dxfversion), 'binary': binary, 'units': units,
        'scale': sc, 'scaleFrom': scale_from, 'layers': layers, 'paths': paths, 'loops': loops,
        'skipped': skipped, 'counts': counts, 'ignored': ignored, 'notes': notes,
    }
