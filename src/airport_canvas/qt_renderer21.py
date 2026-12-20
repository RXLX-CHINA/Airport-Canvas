"""Retained metre-space Qt paths: pan/zoom changes one parent transform.

Qt's scene index clips individual vector records; dashes remain in world units.
No Pillow viewport uploads or per-segment Python redraws on camera movement.
"""
import math,time
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from PySide6 import QtCore as C,QtGui as G,QtWidgets as W
Qt=C.Qt
_fonts={}
def batches(items):
    """Merge only adjacent, identical paint from the SAME editable owner."""
    rows=[];last=None
    for index,e in enumerate(items):
        signature=(e['oid'],e['type'],e.get('stroke'),e.get('fill'),e.get('width',.15),tuple(e.get('dash') or ()),e.get('dash_offset',0),e.get('opacity',1.),e.get('cosmetic_pen',False),e.get('round_caps',False),e.get('screen_weight',1.5),e.get('continuous_pavement',False)) if e['type']!='text' else None
        if signature is not None and rows and signature==last:rows[-1][0].append(index);rows[-1][1].append(e)
        else:rows.append(([index],[e]));last=signature
    return rows
class Camera:
    def __init__(self,canvas):self.canvas=canvas
    def transform(self):return self.canvas.q.viewportTransform()

@lru_cache(maxsize=512)
def base_glyph(family,text):
    font=G.QFont(family)
    font.setPixelSize(100)
    font.setStyleStrategy(G.QFont.StyleStrategy.PreferAntialias)
    path=G.QPainterPath()
    path.addText(0,0,font,text)
    return path,path.boundingRect()


def glyph_path(e):
    from font_paths import font_path
    family='Microsoft YaHei UI';path=font_path(e.get('font','normal'))
    if path not in _fonts:
        identifier=G.QFontDatabase.addApplicationFont(str(path));families=G.QFontDatabase.applicationFontFamilies(identifier);_fonts[path]=families[0] if families else family
    path,box=base_glyph(_fonts[path],e.get('text',''))
    if box.isEmpty():return path
    height=max(.001,e.get('size',4));sy=height/box.height();sx=(e['text_width']/box.width()) if e.get('text_width') else sy;origin=e['points'][0];transform=G.QTransform();transform.translate(*origin);transform.rotate(float(e.get('rotation',0)));transform.scale(sx,-sy);transform.translate(-box.center().x(),-box.center().y());return transform.map(path)

def underlay_signature(geometry):
    return hash(tuple(tuple(map(tuple,points)) for points in geometry))


def underlay_rings(geometry):
    """Outline of the union of one continuous pavement run (no overlaps).

    The combined fill used to be every piece drawn with the winding rule. With
    thousands of overlapping fillets and weld strips, the OpenGL viewport spends
    seconds on that path whenever the zoom changes. Its union covers exactly the
    same area but has no overlapping sub-paths. Returns None if it cannot be built.
    """
    try:
        from geometry11 import polygon,polygons,unary_union
        shape=unary_union([polygon(points) for points in geometry if len(points)>=3])
        rings=[]
        for part in polygons(shape):
            rings.append([list(p) for p in part.exterior.coords[:-1]])
            rings.extend([list(p) for p in ring.coords[:-1]] for ring in part.interiors)
        return rings
    except Exception:
        return None


def prepare_underlays(items):
    """Pre-compute the union outlines off the GUI thread (stored on the run's first item)."""
    from itertools import groupby
    for (continuous,fill),run in groupby(enumerate(items),
            key=lambda entry:(entry[1].get('continuous_pavement') and entry[1].get('opacity',1.)==1.,entry[1].get('fill'))):
        if not continuous or not fill:continue
        run=list(run)
        if len(run)<2:continue
        geometry=[piece['points'] for _,piece in run]
        signature=underlay_signature(geometry)
        cached=run[0][1].get('_underlay_rings')
        if cached and cached[0]==signature:continue
        rings=underlay_rings(geometry)
        if rings is not None:
            run[0][1]['_underlay_rings']=(signature,rings)
    return items


def _underlay_path(first,geometry):
    path=G.QPainterPath()
    cached=first.get('_underlay_rings')
    rings=cached[1] if cached and cached[0]==underlay_signature(geometry) else underlay_rings(geometry)
    if rings is not None:
        path.setFillRule(Qt.FillRule.OddEvenFill)
        for points in rings:
            if len(points)<3:continue
            path.moveTo(*points[0])
            for point in points[1:]:path.lineTo(*point)
            path.closeSubpath()
        return path
    path.setFillRule(Qt.FillRule.WindingFill)
    for points in geometry:
        if len(points)<3:continue
        if sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(points,points[1:]+points[:1]))<0:
            points=list(reversed(points))
        path.moveTo(*points[0])
        for point in points[1:]:path.lineTo(*point)
        path.closeSubpath()
    return path


class CanvasRenderer:
    def __init__(self,canvas,tag='map'):
        self.tag=tag
        self.canvas=canvas;self.items=None;self.origin=None;self.scale=None;self.root=None;self._ids=[];self._record_cache={};self.metrics=dict(rebuilds=0,reuses=0,pans=0,culled=0,last_build_ms=0,camera_ms=0,path_reuses=0,path_updates=0);self.photos=[];self.records=[];self.draw_records={};self.text_items={};self.large_dash_items={};self._pavement_underlays=[]
    def render(self,items,origin,scale):
        start=time.perf_counter();c=self.canvas
        if self.items is not items:
            if self.root is None:
                c.enable_world21();self.root=Camera(c)
            previous_underlays = self._pavement_underlays
            self._pavement_underlays=[]
            combined_fills=set()
            from itertools import groupby
            for (continuous,fill),run in groupby(enumerate(items),
                    key=lambda entry:(entry[1].get('continuous_pavement') and entry[1].get('opacity',1.)==1.,entry[1].get('fill'))):
                if not continuous or not fill:continue
                polygons=list(run)
                if len(polygons)<2:continue
                combined_fills.update(index for index,piece in polygons if not piece.get('stroke'))
                geometry = [piece['points'] for _, piece in polygons]
                slot = len(self._pavement_underlays)
                previous = previous_underlays[slot] if slot < len(previous_underlays) else None
                if previous is not None:
                    identifier, q, old_fill, old_geometry = previous
                    if old_fill == fill and old_geometry == geometry:
                        q.setZValue(polygons[0][0]-.25)
                        self._pavement_underlays.append(previous)
                        continue
                    c.delete(identifier)
                path=_underlay_path(polygons[0][1],geometry)
                # Draw the continuous fill once and preserve the original paths for hit testing.
                q=W.QGraphicsPathItem(path)
                q.setPen(G.QPen(Qt.PenStyle.NoPen))
                q.setBrush(G.QColor(fill))
                q.setZValue(polygons[0][0]-.25)
                c.scene.addItem(q)
                identifier = c.register_world(q,('map','pavement_underlay'))
                self._pavement_underlays.append((identifier, q, fill, geometry))
            for identifier, _, _, _ in previous_underlays[len(self._pavement_underlays):]:
                c.delete(identifier)
            self.draw_records={};counts=defaultdict(int);keep=set()
            for indices,data in batches(items):
                index=indices[0];e=data[0]
                key=(e['oid'],counts[e['oid']]);counts[e['oid']]+=1;keep.add(key);old=self._record_cache.get(key)
                if old and old['data']==data:
                    old['q'].setZValue(index)
                    record=c._items[old['id']]
                    record['combined_pavement_fill']=index in combined_fills
                    c.apply_layer_opacity(record)
                    for original_index in indices:self.draw_records[original_index]=old['q']
                    self.metrics['path_reuses']+=1;continue
                path=G.QPainterPath();points=e['points']
                if e['type']=='text':path=glyph_path(e)
                else:
                    path.setFillRule(Qt.FillRule.WindingFill)
                    for part in data:
                        points=part['points']
                        if not points:continue
                        if part['type']=='polygon' and sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(points,points[1:]+points[:1]))<0:points=list(reversed(points))
                        path.moveTo(*points[0])
                        for p in points[1:]:path.lineTo(*p)
                        if part['type']=='polygon':path.closeSubpath()
                q=old['q'] if old else W.QGraphicsPathItem()
                q.setPath(path);q.setZValue(index);stroke=e.get('stroke');fill=e.get('fill');width=max(.001,float(e.get('width',.15)))
                if e['type']=='text':stroke=fill if e.get('black_outline') else None;fill=e.get('fill');width=max(.08,e.get('size',4)*.055)
                pen=G.QPen(G.QColor('#151a20' if e.get('black_outline') and e['type']=='text' else stroke),width) if stroke else G.QPen(Qt.PenStyle.NoPen);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin);pen.setCapStyle(Qt.PenCapStyle.RoundCap if e.get('round_caps') else Qt.PenCapStyle.FlatCap)
                if e.get('cosmetic_pen'):pen.setCosmetic(True);pen.setWidthF(e.get('screen_weight',1.5))
                if e.get('dash'):
                    pattern=list(e['dash']);pattern=pattern*2 if len(pattern)%2 else pattern;pen.setDashPattern([max(.001,x/width) for x in pattern]);pen.setDashOffset(e.get('dash_offset',0)/width)
                q.setPen(pen);q.setBrush(G.QBrush(G.QColor(fill)) if fill else G.QBrush(Qt.BrushStyle.NoBrush))
                if q.scene() is None:c.scene.addItem(q)
                identifier=old['id'] if old else c.register_world(q,(self.tag,'owner:'+e['oid']))
                record=c._items[identifier]
                record.pop('original_brush',None)
                record['combined_pavement_fill']=index in combined_fills
                c.apply_layer_opacity(record)
                c.update_layer_opacity(identifier,e.get('opacity',1.));self._record_cache[key]=dict(q=q,id=identifier,data=data);self.metrics['path_updates']+=1
                for original_index in indices:self.draw_records[original_index]=q
            for key in set(self._record_cache)-keep:c.delete(self._record_cache.pop(key)['id'])
            self.items=items;self.metrics['rebuilds']+=1;self.metrics['last_build_ms']=(time.perf_counter()-start)*1000
        else:self.metrics['reuses']+=1
        if self.origin!=list(origin):self.metrics['pans']+=1
        c.camera21(origin,scale);self.origin=list(origin);self.scale=scale;self.metrics['camera_ms']=(time.perf_counter()-start)*1000
        if getattr(c,'opengl_viewport',False):
            self._update_underlay_device_cache()

    def _update_underlay_device_cache(self):
        """Reuse modest static fills during GL pans, with a per-canvas pixel budget."""
        view = self.canvas.q
        transform = view.viewportTransform()
        ratio = view.viewport().devicePixelRatioF()
        remaining = 2_000_000
        modes = W.QGraphicsItem.CacheMode
        for _, item, _, _ in self._pavement_underlays:
            rect = transform.mapRect(item.boundingRect())
            width = math.ceil(rect.width() * ratio) + 4
            height = math.ceil(rect.height() * ratio) + 4
            pixels = width * height
            mode = modes.NoCache
            if max(width, height) <= 2048 and pixels <= remaining:
                mode = modes.DeviceCoordinateCache
                remaining -= pixels
            if item.cacheMode() != mode:
                item.setCacheMode(mode)
