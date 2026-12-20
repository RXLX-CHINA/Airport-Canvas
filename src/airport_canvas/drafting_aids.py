"""Viewport-only rulers and drafting constraints. No project geometry is modified here."""
import math
from types import SimpleNamespace
from PySide6 import QtCore as C, QtGui as G
from interface_language import tr
from airport_scene import AREA_KINDS
from curve_model import TAXI_KINDS
import scene_geometry as g

LINES = {*TAXI_KINDS, 'RUNWAY', 'ROAD'}
POLYGONS = AREA_KINDS | {'APRON_DEICE_POLY'}
BUILDINGS = {'TERMINAL19','OTHER_BUILDING19'}
DRAWING = LINES | POLYGONS | BUILDINGS | {'STAND'}
REFERENCE_KINDS = LINES | AREA_KINDS
MODES = ('自动判断平行或垂直','仅平行','仅垂直')


def project(origin, point, unit, choice=0):
    dx,dy = point[0]-origin[0],point[1]-origin[1]
    x,y = unit
    normal = choice==2 or (choice==0 and abs(dx*y-dy*x)>abs(dx*x+dy*y))
    if normal:x,y=-y,x
    t=dx*x+dy*y
    return [origin[0]+t*x,origin[1]+t*y],(x,y),normal


def graduation(zoom):
    target=90/zoom
    base=10**math.floor(math.log10(target))
    return next(m*base for m in (1,2,5,10) if m*base>=target)


def reference(app,point):
    # The rendered double yellow lines follow actual flares and fillets. Only
    # inspect these paths on a pick, never reconstruct a surface on mouse move.
    edge=None
    gap=7/app.zoom
    if not app.sketch_active and not app.active_special_view():
        for item in getattr(app,'render_items',()):
            if not item.get('taxi_edge11'):continue
            oid=item['oid']
            if oid not in app.scene.assets or not app.can_edit_object(oid):continue
            d,s,q=g.project(item['points'],point)
            if d<gap:
                gap=d
                edge=(app.scene,oid,q,g.at(item['points'],s)[1])
    if edge:return edge
    best=12/app.zoom
    result=None
    for oid,a in app.scene.assets.items():
        kind=a['kind']
        if kind not in REFERENCE_KINDS or not app.can_edit_object(oid):continue
        pts=a['points']
        if len(pts)<2:continue
        if kind in AREA_KINDS:
            segments=zip(pts,pts[1:]+pts[:1])
        else:
            segments=zip(pts,pts[1:])
        half=float(a['props'].get('width') or 0)/2 if kind in LINES else 0
        for i,(u,v) in enumerate(segments):
            dx,dy=v[0]-u[0],v[1]-u[1]
            length=math.hypot(dx,dy)
            if length<1e-8:continue
            x,y=dx/length,dy/length
            along=(point[0]-u[0])*x+(point[1]-u[1])*y
            cross=(point[1]-u[1])*x-(point[0]-u[0])*y
            t=min(length,max(0,along))
            # Axis or either pavement side. For a point inside a wide strip use
            # the local tangent even if the centre is outside the pick radius.
            side=min((0,half,-half),key=lambda s:abs(cross-s))
            d=math.hypot(along-t,cross-side)
            if half and abs(cross)<=half and 0<=along<=length:
                d=min(d,10/app.zoom)
            direction=(x,y)
            if half and abs(cross)<=half:
                ends=([0] if i==0 else [])+([length] if i==len(pts)-2 else [])
                for end in ends:
                    if abs(along-end)<d:
                        d=abs(along-end);t=end;side=cross;direction=(-y,x)
            if d<best:
                best=d
                result=(app.scene,oid,(u[0]+x*t-y*side,u[1]+y*t+x*side),direction)
    return result


def aligned_snap(app,q,direction):
    """Only snap at an actual crossing with the constrained ray."""
    tol=12/app.zoom
    if app.mode in TAXI_KINDS:
        from curve_model import snap
        hit=snap(app.scene,q,tol,visible=app.can_edit_object)
    elif app.mode=='ROAD':
        from roads10 import hit as road_hit
        hit=road_hit(app.scene,q,tol)
    else:return None
    if not hit or not app.can_edit_object(hit[1]):return None
    if math.dist(hit[3],q)<1e-7:return hit
    path=app.scene.assets[hit[1]]['points']
    if hasattr(hit,'source'):
        from guidance20 import routes
        path=routes(app.scene).get(hit.source[0],{}).get('points',path)
    x,y=direction
    closest=None
    for u,v in zip(path,path[1:]):
        dx,dy=v[0]-u[0],v[1]-u[1]
        det=x*dy-y*dx
        if abs(det)<1e-10:continue
        s=((u[0]-q[0])*y-(u[1]-q[1])*x)/det
        if not 0<=s<=1:continue
        p=[u[0]+s*dx,u[1]+s*dy]
        if math.dist(p,q)<tol:
            tol=math.dist(p,q);closest=p
    if closest is None:return None
    _,station,_=g.project(app.scene.assets[hit[1]]['points'],closest)
    return tol,hit[1],station,closest


class Drafting:
    def __init__(self,app):
        self.app=app
        self.ref=None
        self.picking=False
        self.choice=0
        self.guide=None
        self.last=None
        view=app.canvas.q
        view.drafting=self
        display=app.display_menu14.q
        self.ruler=display.addAction(tr('画布标尺')+'  R')
        self.ruler.setCheckable(True)
        self.ruler.toggled.connect(self.toggle_ruler)
        menu=display.addMenu(tr('参照绘制'))
        menu.addAction(tr('拾取参照方向')+'  P',self.pick)
        self.group=G.QActionGroup(view)
        for i,title in enumerate(MODES):
            act=menu.addAction(tr(title))
            self.group.addAction(act)
            act.setCheckable(True);act.setChecked(i==0)
            act.triggered.connect(lambda checked,i=i:self.choose(i))
        menu.addSeparator()
        menu.addAction(tr('清除参照'),self.clear)

    def toggle_ruler(self,enabled):
        self.app.canvas.ruler_margin=24 if enabled else 0
        self.app.place_nav11()
        self.app.redraw()
        self.update()

    def update(self):
        self.app.canvas.q.viewport().update()

    def change_guide(self,guide):
        viewport=self.app.canvas.q.viewport()
        for line in (self.guide,guide):
            if line:
                start,end,_=line
                box=C.QRectF(C.QPointF(*self.app.screen(start)),C.QPointF(*self.app.screen(end)))
                viewport.update(box.normalized().adjusted(-190,-50,190,50).toAlignedRect())
        self.guide=guide

    def choose(self,i):
        self.choice=i
        self.update()
        if not self.ref:self.pick()
        else:self.refresh()

    def pick(self):
        self.picking=True
        self.guide=None
        self.app.canvas.focus_set()
        self.app.status.set(tr('单击道面中线或边缘拾取方向，Esc 取消拾取。'))
        self.update()
        return 'break'

    def clear(self):
        self.ref=None;self.picking=False;self.guide=None
        self.update()
        self.app.status.set(tr('已清除参照方向。'))
        self.refresh()
        return 'break'

    def cancel(self):
        if not (self.picking or self.ref):
            return False
        self.clear()
        return True

    def refresh(self):
        if self.last and self.anchor() is not None:
            self.app.pointer(self.last)
        else:self.update()

    def modifier(self,mask,pressed):
        if self.last and not self.picking and self.anchor() is not None:
            e=self.last
            e.state=e.state|mask if pressed else e.state&~mask
            self.refresh()

    def anchor(self):
        a=self.app
        if a._space11 or a._pan11 or a.__dict__.get('_stand_row'):return None
        if a.mode in BUILDINGS and a.values19['shape']=='CUSTOM':
            return a._polygon19[-1] if a._polygon19 else None
        if a.mode in LINES|POLYGONS or (a.mode=='STAND' and not a._stand_exit_pending58):
            return a.points[-1] if a.points else None
        return None

    def handle(self,e,click=False):
        a=self.app
        if a._space11 or a._pan11:return e
        if click and self.ruler.isChecked() and min(e.x,e.y)<22:return None
        if not self.ref and not self.guide and not self.picking and a.mode not in DRAWING:return e
        if self.ref and (self.ref[0] is not a.scene or self.ref[1] not in a.scene.assets
                         or not a.can_edit_object(self.ref[1])):
            self.ref=None;self.guide=None;self.update()
        if self.picking:
            if click:
                hit=reference(a,a.world(e.x,e.y))
                if hit is None:
                    a.status.set(tr('未找到参照，请靠近可见道面或边缘。'))
                else:
                    self.ref=hit;self.picking=False;self.last=None
                    a.status.set(tr('已锁定参照方向。Ctrl 临时正交，Shift 沿用原约束，Esc 清除。'))
                    self.update()
            return None
        if not click:self.last=SimpleNamespace(x=e.x,y=e.y,state=getattr(e,'state',0),widget=a.canvas)
        else:self.last=None
        state=getattr(e,'state',0)
        anchor=self.anchor() if self.ref or state&4 else None
        if anchor is None or (state&1 and not state&4):
            if self.guide:
                self.change_guide(None)
            return e
        ctrl=bool(state&4)
        unit=(1,0) if ctrl else self.ref[3]
        q,axis,normal=project(anchor,a.world(e.x,e.y),unit,0 if ctrl else self.choice)
        hit=aligned_snap(a,q,axis)
        if hit:q=hit[3]
        if click and math.dist(q,anchor)<1e-6:return None
        label=('铅垂' if normal else '水平') if ctrl else ('垂直' if normal else '平行')
        self.change_guide(None if click else (anchor,q,tr(label)))
        x,y=a.screen(q)
        return SimpleNamespace(**dict(getattr(e,'__dict__',{}),x=x,y=y,state=state&~1,direction_hit=hit))

    def paint(self,p):
        a=self.app
        if not (self.ref or self.guide or self.ruler.isChecked() or self.picking):return
        p.save()
        try:
            p.resetTransform()
            v=a.canvas.q.viewport()
            w,h=v.width(),v.height()
            font=p.font();font.setPixelSize(12);p.setFont(font)
            if self.ref and self.ref[0] is a.scene and self.ref[1] in a.scene.assets:
                _,oid,origin,(x,y)=self.ref
                reach=(math.hypot(w,h)+math.dist(a.screen(origin),(w/2,h/2)))/a.zoom
                p.setPen(G.QPen(G.QColor('#ed8c1c'),2,C.Qt.DashLine))
                p.drawLine(*[C.QPointF(*a.screen((origin[0]+k*x,origin[1]+k*y))) for k in (-reach,reach)])
            if self.guide:
                start,q,label=self.guide
                p.setPen(G.QPen(G.QColor('#0098bf'),2,C.Qt.DashLine))
                point=C.QPointF(*a.screen(q))
                p.drawLine(C.QPointF(*a.screen(start)),point)
                p.drawEllipse(point,4,4)
                message=f'{label}   {math.dist(start,q):.2f} m'
                width=p.fontMetrics().horizontalAdvance(message)+14
                rect=C.QRect(max(23,min(w-width,int(point.x()+14))),max(24,min(h-24,int(point.y()-34))),width,23)
                p.fillRect(rect,G.QColor('#164160'));p.setPen(G.QColor('white'))
                p.drawText(rect,C.Qt.AlignCenter,message)
            if self.ruler.isChecked():self.paint_rulers(p,w,h)
            if self.picking or self.ref:
                message=tr('拾取参照方向') if self.picking else tr(MODES[self.choice])
                message+='   ·   Esc'
                width=p.fontMetrics().horizontalAdvance(message)+16
                rect=C.QRect((w-width)//2,29,width,23)
                p.fillRect(rect,G.QColor('#834816'));p.setPen(G.QColor('white'))
                p.drawText(rect,C.Qt.AlignCenter,message)
        finally:p.restore()

    def paint_rulers(self,p,w,h):
        a=self.app
        step=graduation(a.zoom)
        pitch=step*a.zoom/5
        p.setRenderHint(G.QPainter.Antialiasing,False)
        if a.dark_mode_enabled():
            background, corner, ink, border = '#243b50', '#102334', '#e1edf5', '#516b81'
        else:
            background, corner, ink, border = '#f2f6fa', '#dce6ef', '#243b50', '#a8b9c8'
        p.setPen(G.QColor(ink))
        font=p.font();font.setPixelSize(11);p.setFont(font)
        for vertical,extent in ((False,w),(True,h)):
            p.save()
            if vertical:p.translate(0,h);p.rotate(-90)
            p.fillRect(0,0,extent,22,G.QColor(background))
            p.setPen(G.QColor(border))
            p.drawLine(0,21,extent,21)
            p.setPen(G.QColor(ink))
            zero=h-a.origin[1] if vertical else a.origin[0]
            for i in range(math.ceil(-zero/pitch),math.floor((extent-zero)/pitch)+1):
                pos=round(zero+pitch*i)
                p.drawLine(pos,14 if i%5 else 2,pos,21)
                if not i%5:
                    label=f'{i*step/5:g}'
                    if pos>=20 and pos+6+p.fontMetrics().horizontalAdvance(label)<extent:
                        p.drawText(pos+4,13,label)
            p.restore()
        p.fillRect(0,0,22,22,G.QColor(corner))
        p.drawText(C.QRect(0,0,22,22),C.Qt.AlignCenter,'m')

