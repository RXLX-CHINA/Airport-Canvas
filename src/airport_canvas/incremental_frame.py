"""Local frame update after an edit (runtime only; no change to the project data).

After a local edit (dragging a node, moving or resizing an object) only the
neighbourhood of the change needs new drawing.  This module

1. finds what changed between the previous frame's snapshot and the new data
   (records, generated markings) and turns it into "dirty" world rectangles;
2. builds a cropped scene containing every object within a generous halo of
   those rectangles and runs the *unchanged* display pipeline on it, with the
   generated markings of the full scene;
3. splices the result into the previous frame: everything outside the dirty
   rectangles is kept, everything inside is replaced, lines crossing the
   border are cut exactly at it (dash phase preserved), grouped objects such
   as sign boards move as a unit, and draw order is merged from both lists.

Anything it cannot handle safely returns ``None`` and the caller falls back to
the complete frame.  The editor still computes the complete frame when it is
idle, so the screen always converges on the full result.
"""
import math
import time

INNER = 40.0        # metres added around every changed object
HALO = 150.0        # context kept around the dirty area for the cropped run
MAX_FRACTION = .30  # above this share of the airport the full frame is cheaper
MAX_CROP_SHARE = .40  # the cropped run must stay well below the complete one
MAX_BOXES = 24
_TOP_LEVEL_LOCAL = {'assets', 'movements', 'generated_overrides', 'junctions'}
last_reason = ''   # why the last call fell back to the complete frame (diagnostics)


def _fallback(reason):
    global last_reason
    last_reason = reason
    return None


# ------------------------------------------------------------------ geometry
def _bbox(points):
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return (min(xs), min(ys), max(xs), max(ys))


def _grow(box, d):
    return (box[0] - d, box[1] - d, box[2] + d, box[3] + d)


def _hit(a, b):
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def _inside(a, b):
    return b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3]


def _merge_boxes(boxes):
    """Union overlapping rectangles until the set is stable."""
    boxes = [tuple(b) for b in boxes if b]
    changed = True
    while changed and len(boxes) > 1:
        changed = False
        out = []
        while boxes:
            b = boxes.pop()
            for i, o in enumerate(out):
                if _hit(b, o):
                    out[i] = (min(b[0], o[0]), min(b[1], o[1]), max(b[2], o[2]), max(b[3], o[3]))
                    changed = True
                    break
            else:
                out.append(b)
        boxes = out
    return boxes


def _asset_box(a):
    box = _bbox(a.get('points') or [])
    if box is None:
        return None
    p = a.get('props') or {}
    reach = 0.0
    for key in ('width', 'shoulder', 'shoulder_width', 'strip_width'):
        try:
            v = float(p.get(key) or 0)
        except (TypeError, ValueError):
            v = 0.0
        reach = max(reach, v)
    return _grow(box, reach + 10.0)


def _ids_in(value, ids, found):
    kind = type(value)
    if kind is str:
        if value in ids:
            found.add(value)
    elif kind is dict:
        for k, v in value.items():
            if k != 'points':
                _ids_in(v, ids, found)
    elif kind in (list, tuple):
        if value and type(value[0]) in (int, float):
            return
        for v in value:
            _ids_in(v, ids, found)


# ------------------------------------------------------------------- change set
def dirty_boxes(prev_data, data, prev_generated, generated, prev_scene=None, scene=None):
    """World rectangles touched by the edit, or None when it is not local."""
    for key in set(prev_data) | set(data):
        if key in _TOP_LEVEL_LOCAL:
            continue
        if prev_data.get(key) != data.get(key):
            return _fallback('project setting changed: ' + str(key))
    boxes = []
    for section in ('assets', 'movements'):
        before = prev_data.get(section) or {}
        after = data.get(section) or {}
        for oid in set(before) | set(after):
            a, b = before.get(oid), after.get(oid)
            if a == b:
                continue
            for record, sc in ((a, prev_scene), (b, scene)):
                if not record:
                    continue
                if section == 'assets':
                    box = _asset_box(record)
                else:
                    box = _movement_box(sc, oid)
                if box is None:
                    return _fallback('no extent for ' + str(oid))
                boxes.append(box)
    overrides_a = prev_data.get('generated_overrides') or {}
    overrides_b = data.get('generated_overrides') or {}
    touched = {k for k in set(overrides_a) | set(overrides_b) if overrides_a.get(k) != overrides_b.get(k)}
    for oid in set(prev_generated) | set(generated):
        a, b = prev_generated.get(oid), generated.get(oid)
        if a != b or oid in touched:
            for record in (a, b):
                if record:
                    box = _bbox(record.get('points') or [])
                    if box is None:
                        return _fallback('no extent for generated ' + str(oid))
                    boxes.append(_grow(box, 25.0))
    junctions_a = prev_data.get('junctions') or {}
    junctions_b = data.get('junctions') or {}
    if junctions_a != junctions_b:
        # Junction settings are keyed by junction id; locate them through the
        # crossing table of either state.
        for jid in {k for k in set(junctions_a) | set(junctions_b) if junctions_a.get(k) != junctions_b.get(k)}:
            before,after=junctions_a.get(jid,{}),junctions_b.get(jid,{})
            changed={key for key in before.keys()|after.keys() if before.get(key)!=after.get(key)}
            guide_keys=None
            if changed<={'guide_radii','surface_radii'}:
                guide_keys=set()
                for field in changed:
                    previous,current=before.get(field,{}),after.get(field,{})
                    guide_keys.update(key for key in previous.keys()|current.keys()
                                      if previous.get(key)!=current.get(key))
            extents = [box for state in (prev_scene, scene) if (box := _junction_box(state, jid, guide_keys))]
            if not extents:
                return _fallback('junction not located ' + str(jid))
            boxes.extend(extents)
    if not boxes:
        return []
    boxes = _merge_boxes([_grow(b, INNER) for b in boxes])
    if len(boxes) > MAX_BOXES:
        return _fallback(f'{len(boxes)} separate changed areas')
    return boxes


def _movement_box(scene, mid):
    if scene is None:
        return None
    try:
        from pavement_geometry import route_objects
        route = route_objects(scene).get(mid)
    except Exception:
        route = None
    if route and route.get('points'):
        width = float(route.get('props', {}).get('width') or route.get('width') or 23)
        return _grow(_bbox(route['points']), width + 10.0)
    m = scene.movements.get(mid) or {}
    boxes = [_asset_box(scene.assets[m[s]['asset']]) for s in ('from', 'to')
             if isinstance(m.get(s), dict) and m[s].get('asset') in scene.assets]
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _junction_box(scene, jid, guide_keys=None):
    if scene is None:
        return None
    try:
        from pavement_geometry import crossings, fillets, turn_guides
        for j in crossings(scene):
            if j.get('id') == jid:
                p = j.get('point')
                if p:
                    points = [p]
                    for outer in (False, True):
                        for patch in fillets(scene, j, outer):
                            if guide_keys is not None and patch.get('key') not in guide_keys:continue
                            points.extend(patch['polygon'])
                            for weld in patch.get('welds', ()):
                                points.extend(weld)
                    for guide in turn_guides(scene,j):
                        if guide_keys is not None and guide.get('key') not in guide_keys:continue
                        points.extend(guide['points'])
                    return _grow(_bbox(points), 30.)
    except Exception:
        return None
    return None


# ------------------------------------------------------------------ crop scene
def crop_data(data, generated, regions):
    """Scene data restricted to the objects near ``regions`` (plus references)."""
    assets = data.get('assets') or {}
    movements = data.get('movements') or {}
    keep = {oid for oid, a in assets.items()
            if (lambda box: box is not None and any(_hit(box, r) for r in regions))(_asset_box(a))}
    ids = set(assets) | set(movements)
    keep_moves = set()
    from pavement_geometry import route_objects
    from airport_scene import AirportScene
    full = AirportScene(data, share_data=True, validate=False)
    routes = route_objects(full)
    for mid, m in movements.items():
        route = routes.get(mid)
        box = _bbox(route['points']) if route and route.get('points') else None
        ends = {m[s].get('asset') for s in ('from', 'to') if isinstance(m.get(s), dict)}
        if (box is not None and any(_hit(_grow(box, 30), r) for r in regions)) or ends & keep:
            keep_moves.add(mid)
    gen_keep = {}
    for oid, g in generated.items():
        box = _bbox(g.get('points') or [])
        if box is not None and any(_hit(box, r) for r in regions):
            gen_keep[oid] = g
    # Reference closure: everything a kept record names must exist.
    pending = set(keep) | set(keep_moves)
    for g in gen_keep.values():
        _ids_in(g, ids, pending)
    seen = set()
    while pending:
        oid = pending.pop()
        if oid in seen:
            continue
        seen.add(oid)
        record = assets.get(oid) or movements.get(oid)
        if record is None:
            continue
        (keep if oid in assets else keep_moves).add(oid)
        found = set()
        _ids_in(record, ids, found)
        pending |= found - seen
    for mid in list(keep_moves):
        m = movements[mid]
        for s in ('from', 'to'):
            if isinstance(m.get(s), dict) and m[s].get('asset') in assets:
                keep.add(m[s]['asset'])
    # Generated markings owned by kept objects come along (their owner exists).
    for oid, g in generated.items():
        if oid not in gen_keep and g.get('owner') in keep:
            box = _bbox(g.get('points') or [])
            if box is not None and any(_hit(box, _grow(r, HALO)) for r in regions):
                gen_keep[oid] = g
    cropped = dict(data)
    cropped['assets'] = {k: v for k, v in assets.items() if k in keep}
    cropped['movements'] = {k: v for k, v in movements.items() if k in keep_moves}
    if cropped.get('bitmap_layers'):
        cropped['bitmap_layers'] = {}
    return cropped, gen_keep


# ----------------------------------------------------------------------- splice
EPS = .02   # metres of overlap at the seam so antialiased edges do not show


def item_boxes(items):
    """Scan each path once without flattening the entire frame into arrays."""
    boxes = []
    for item in items:
        points = item.get('points')
        if not points:
            boxes.append(None)
            continue
        x0 = x1 = points[0][0]
        y0 = y1 = points[0][1]
        for point in points:
            x, y = point[0], point[1]
            if x < x0: x0 = x
            elif x > x1: x1 = x
            if y < y0: y0 = y
            elif y > y1: y1 = y
        boxes.append((float(x0), float(y0), float(x1), float(y1)))
    return boxes


def _classify(box, inner):
    if box is None:
        return 'out'
    hit = False
    for r in inner:
        if _inside(box, r):
            return 'in'
        if _hit(box, r):
            hit = True
    return 'span' if hit else 'out'


def _lines_of(geometry):
    stack = [geometry]
    while stack:
        g = stack.pop()
        if g.is_empty:
            continue
        if g.geom_type in ('LineString', 'LinearRing'):
            yield g
        elif g.geom_type == 'Polygon':
            yield g
        elif hasattr(g, 'geoms'):
            stack.extend(g.geoms)


def _cut_line(item, points, clip, inside):
    from shapely.geometry import LineString, Point
    if len(points) < 2:
        return []
    line = LineString(points)
    if line.length <= 0:
        return []
    part = line.intersection(clip) if inside else line.difference(clip)
    pieces = [g for g in _lines_of(part) if g.geom_type != 'Polygon']
    out = []
    for piece in sorted(pieces, key=lambda p: line.project(Point(p.coords[0]))):
        coords = [[float(c[0]), float(c[1])] for c in piece.coords]
        if len(coords) < 2:
            continue
        row = dict(item, points=coords)
        if item.get('dash'):
            row['dash_offset'] = item.get('dash_offset', 0) + line.project(Point(coords[0]))
        out.append(row)
    return out


def _polygon_pieces(points, rects, inside):
    """Hole-free polygon pieces inside (or outside) the rectangles."""
    from shapely.geometry import Polygon, box as shape_box
    shape = Polygon(points)
    if not shape.is_valid:
        shape = shape.buffer(0)
    if shape.is_empty:
        return []
    if inside:
        parts = [shape.intersection(shape_box(*_grow(r, EPS))) for r in rects]
    else:
        parts = [shape]
        big = 1e9
        for r in rects:
            x0, y0, x1, y1 = r
            if not _hit(r, shape.bounds):
                continue
            nxt = []
            for p in parts:
                if not _hit(r, p.bounds):
                    nxt.append(p)
                    continue
                for strip in ((-big, y1 - EPS, big, big), (-big, -big, big, y0 + EPS),
                              (-big, y0, x0 + EPS, y1), (x1 - EPS, y0, big, y1)):
                    nxt.append(p.intersection(shape_box(*strip)))
            parts = nxt
    rings = []
    for part in parts:
        for g in _lines_of(part):
            if g.geom_type == 'Polygon' and g.area > 1e-9:
                rings.append([[float(x), float(y)] for x, y in list(g.exterior.coords)[:-1]])
    return rings


def _cut_item(item, inner, clip, inside):
    """Pieces of one spanning item; None if it cannot be cut faithfully."""
    if item.get('opacity', 1.) < 1:
        return None
    kind = item['type']
    if kind == 'line':
        return _cut_line(item, item['points'], clip if inside else clip, inside)
    if kind == 'polygon':
        rows = []
        if item.get('fill'):
            for ring in _polygon_pieces(item['points'], inner, inside):
                row=dict(item, points=ring, stroke=None)
                row.pop('surface_radius_edges',None)
                rows.append(row)
            if rows and item.get('surface_radius_edges'):
                rows[0]['surface_radius_edges']=[
                    dict(edge,arc=piece['points'])
                    for edge in item['surface_radius_edges']
                    for piece in _cut_line(dict(points=edge['arc']),edge['arc'],clip,inside)]
        if item.get('stroke'):
            outline = dict(item, type='line', fill=None)
            ring = list(item['points']) + [item['points'][0]]
            rows.extend(_cut_line(outline, ring, clip, inside))
        return rows
    return None


def _classify_many(boxes, inner):
    """Vectorised ``_classify``: 0 = out, 1 = in, 2 = span (None boxes are out)."""
    import numpy as np
    n = len(boxes)
    arr = np.full((n, 4), np.nan)
    present = [i for i, b in enumerate(boxes) if b is not None]
    if present:
        arr[present] = np.asarray([boxes[i] for i in present], dtype=float)
    valid = ~np.isnan(arr[:, 0])
    inside = np.zeros(n, bool)
    hit = np.zeros(n, bool)
    for r in inner:
        inside |= valid & (arr[:, 0] >= r[0]) & (arr[:, 1] >= r[1]) & (arr[:, 2] <= r[2]) & (arr[:, 3] <= r[3])
        hit |= valid & ~((arr[:, 2] < r[0]) | (r[2] < arr[:, 0]) | (arr[:, 3] < r[1]) | (r[3] < arr[:, 1]))
    codes = np.where(inside, 1, np.where(hit, 2, 0))
    return codes, arr, valid


def _signature(item):
    pts = item.get('points') or ()
    first = pts[0] if pts else (0, 0)
    return (item['type'], item.get('oid'), item.get('stroke'), item.get('fill'),
            round(first[0], 2), round(first[1], 2), len(pts))


def splice(previous, local, inner, safe, previous_boxes=None):
    """Previous frame outside ``inner`` + local frame inside, order preserved.

    Returns None when an object that must stay whole (a sign board, a text, a
    translucent shape) straddles the border and the local run cannot be
    trusted for all of it.
    """
    from shapely.geometry import box as shape_box
    from shapely.ops import unary_union
    shrink = unary_union([shape_box(*_grow(r, -EPS)) for r in inner])
    grow = unary_union([shape_box(*_grow(r, EPS)) for r in inner])
    boxes_prev = previous_boxes if previous_boxes is not None else item_boxes(previous)
    boxes_local = item_boxes(local)

    def board(item):
        return item.get('sign_board21_2') or item['type'] == 'text'

    def group_boxes(items, boxes):
        found = {}
        for item, b in zip(items, boxes):
            if not board(item) or b is None:
                continue
            key = item.get('oid')
            g = found.get(key)
            found[key] = b if g is None else (min(g[0], b[0]), min(g[1], b[1]), max(g[2], b[2]), max(g[3], b[3]))
        return found
    groups_prev = group_boxes(previous, boxes_prev)
    groups_local = group_boxes(local, boxes_local)
    whole = set()
    for key in set(groups_prev) | set(groups_local):
        classes = {_classify(groups_prev.get(key), inner) if key in groups_prev else None,
                   _classify(groups_local.get(key), inner) if key in groups_local else None}
        if 'span' in classes or classes == {'in', 'out'}:
            # Straddling boards come whole from the local run if it saw all of them.
            if key not in groups_local or not any(_inside(groups_local[key], s) for s in safe):
                return _fallback('object across the border: ' + str(key))
            whole.add(key)

    import numpy as np
    codes, arr, valid = _classify_many(boxes_prev, inner)
    # out_prev[i] is None for an untouched item (kept as it is), else its rows.
    out_prev = [None] * len(previous)
    touched_boards = {key for key, b in groups_prev.items() if key in whole or _classify(b, inner) != 'out'}
    for i in np.flatnonzero(codes).tolist():
        item = previous[i]
        if board(item):
            continue
        if codes[i] == 1:
            out_prev[i] = []
        else:
            rows = _cut_item(item, inner, shrink, False)
            if rows is None:
                return _fallback('cannot cut ' + item['type'] + ' ' + str(item.get('oid')))
            out_prev[i] = rows
    if touched_boards:
        for i, item in enumerate(previous):
            if board(item):
                key = item.get('oid')
                if key in touched_boards:
                    cls = 'in' if key in whole else _classify(groups_prev.get(key), inner)
                    out_prev[i] = [] if cls == 'in' else None
                else:
                    out_prev[i] = None
    # Anchors: local items that lie outside the changed area are matched to
    # their counterparts in the previous frame; only items near the cropped
    # area can match, so only those are indexed.
    present = [b for b in boxes_local if b is not None]
    if present:
        ext = (min(b[0] for b in present), min(b[1] for b in present),
               max(b[2] for b in present), max(b[3] for b in present))
        near = valid & ~((arr[:, 2] < ext[0]) | (ext[2] < arr[:, 0]) | (arr[:, 3] < ext[1]) | (ext[3] < arr[:, 1]))
    else:
        near = np.zeros(len(previous), bool)
    index_of = {}
    for i in np.flatnonzero(near).tolist():
        index_of.setdefault(_signature(previous[i]), []).append(i)
    used = {}
    attach = {}
    anchor = -1
    for item, b in zip(local, boxes_local):
        if board(item):
            key = item.get('oid')
            cls = 'in' if key in whole else _classify(groups_local.get(key), inner)
            rows = [item] if cls == 'in' else []
        else:
            cls = _classify(b, inner)
            if cls == 'in':
                rows = [item]
            elif cls == 'out':
                rows = []
            else:
                rows = _cut_item(item, inner, grow, True)
                if rows is None:
                    return _fallback('cannot cut ' + item['type'] + ' ' + str(item.get('oid')))
        if rows:
            attach.setdefault(anchor, []).extend(rows)
            continue
        sig = _signature(item)
        candidates = index_of.get(sig)
        if candidates:
            k = used.get(sig, 0)
            while k < len(candidates) and candidates[k] <= anchor:
                k += 1
            if k < len(candidates):
                anchor = candidates[k]
                used[sig] = k + 1
    out = list(attach.get(-1, ()))
    for i, rows in enumerate(out_prev):
        if rows is None:
            out.append(previous[i])
        else:
            out.extend(rows)
        if i in attach:
            out.extend(attach[i])
    return out


# ------------------------------------------------------------------ entry point
def build_local_frame(prev, data, options, multicore=True):
    """``prev`` = dict(data=..., items=[...], generated={...}).  Returns the
    frame tuple of ``live_gui.build_frame`` plus stats, or None to fall back."""
    from airport_scene import AirportScene
    from automatic_markings import generated_markings
    from scene_render import display_list
    from pavement_geometry import crossings
    global last_reason
    last_reason = ''
    start = time.perf_counter()
    scene = AirportScene(data, share_data=True, validate=False)
    scene.multicore_enabled = multicore
    scene.parallel_frames = multicore
    # generated_markings needs the pavement surfaces (no-entry boards): build
    # them in a worker meanwhile, exactly as the complete frame does.
    __import__('frame_parallel').prefetch_surfaces(scene)
    stand_designs = {}
    generated = generated_markings(scene, stand_designs=stand_designs)
    t_generated = time.perf_counter()
    prev_scene = AirportScene(prev['data'], share_data=True, validate=False)
    inner = dirty_boxes(prev['data'], data, prev['generated'], generated, prev_scene, scene)
    if inner is None:
        return None, generated, stand_designs, scene
    if not inner:
        return (prev['items'], generated, crossings(scene), (time.perf_counter() - start) * 1000), generated, stand_designs, scene
    world = _bbox([p for a in scene.assets.values() for p in (a.get('points') or [])])
    if world is not None:
        area = max(1.0, (world[2] - world[0]) * (world[3] - world[1]))
        dirty = sum((r[2] - r[0]) * (r[3] - r[1]) for r in inner)
        if dirty > MAX_FRACTION * area:
            _fallback(f'changed area {dirty/area:.0%} of the airport')
            return None, generated, stand_designs, scene
    regions = [_grow(r, HALO) for r in inner]
    safe = [_grow(r, HALO * .6) for r in inner]
    cropped, local_generated = crop_data(data, generated, regions)
    if len(cropped['assets']) > MAX_CROP_SHARE * max(1, len(scene.assets)):
        _fallback(f"nearby area holds {len(cropped['assets'])} of {len(scene.assets)} objects")
        return None, generated, stand_designs, scene
    local_scene = AirportScene(cropped, share_data=True, validate=False)
    local_scene.multicore_enabled = multicore
    local_scene.parallel_frames = multicore
    # The cropped scene is small but its run is on the critical path: let it
    # use the warm worker processes like a complete frame does.
    local_scene.parallel_min_assets = 1
    __import__('frame_parallel').prefetch_surfaces(local_scene)
    import boards24
    heights = {}
    for item in prev['items']:
        if item.get('sign_board21_2') and item.get('face_height24'):
            heights[item.get('oid')] = max(heights.get(item.get('oid'), 0), item['face_height24'])
    boards24._local_frame.heights = heights
    try:
        local_items = display_list(local_scene, *options, generated=local_generated, stand_designs=stand_designs)
    except boards24.LocalBoardsUnknown as exc:
        _fallback('sign boards: ' + str(exc))
        return None, generated, stand_designs, scene
    finally:
        boards24._local_frame.heights = None
    t_local = time.perf_counter()
    items = splice(prev['items'], local_items, inner, safe, prev.get('boxes'))
    if items is None:
        return None, generated, stand_designs, scene
    ms = (time.perf_counter() - start) * 1000
    stats = dict(generated_ms=(t_generated - start) * 1000, local_ms=(t_local - t_generated) * 1000,
                 splice_ms=(time.perf_counter() - t_local) * 1000, boxes=len(inner),
                 local_assets=len(cropped['assets']), assets=len(scene.assets))
    return (items, generated, crossings(scene), ms, stats), generated, stand_designs, scene
