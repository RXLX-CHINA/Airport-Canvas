"""Qt Graphics View overlay canvas and Pillow-to-Qt icon conversion."""
import io,math
from collections import defaultdict
from qt_core21 import *
from qt_widgets21 import Scrollable
import qt_core21 as core
import shiboken6
from gestures import Gesture,GestureType

class PhotoImage:
    def __init__(self,image=None,master=None,file=None,**kw):
        from PIL import Image
        application();self.image=(image or Image.open(file)).convert('RGBA').copy();raw=self.image.tobytes();qimage=G.QImage(raw,self.image.width,self.image.height,G.QImage.Format.Format_RGBA8888).copy();self.pixmap=G.QPixmap.fromImage(qimage)
    def width(self):return self.image.width
    def height(self):return self.image.height
def getimage(photo):return photo.image.copy()
ImageTk=SimpleNamespace(PhotoImage=PhotoImage,getimage=getimage)

class CanvasView(W.QGraphicsView):
    def drawForeground(self,painter,rect):
        super().drawForeground(painter,rect)
        aids=getattr(self,'drafting',None)
        if aids is not None:aids.paint(painter)

class Canvas(Scrollable,Widget):
    native=CanvasView;class_name='Canvas'
    def __init__(self,*args,**kw):self._items={};self._tags=defaultdict(set);self._item_id=0;self._z=0;self._embedded=[];self._map_visible21=None;self._map_visibility_dirty21=False;super().__init__(*args,**kw)
    def make_native(self,master):
        q=super().make_native(master);self.scene=W.QGraphicsScene(q);q.setScene(self.scene);q.setFrameShape(W.QFrame.Shape.NoFrame);q.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignTop);q.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);q.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);q.setRenderHints(G.QPainter.RenderHint.Antialiasing|G.QPainter.RenderHint.TextAntialiasing|G.QPainter.RenderHint.SmoothPixmapTransform);q.setViewportUpdateMode(W.QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate);q.setOptimizationFlag(W.QGraphicsView.OptimizationFlag.DontSavePainterState,False);q.setOptimizationFlag(W.QGraphicsView.OptimizationFlag.DontAdjustForAntialiasing,True);q.setCacheMode(W.QGraphicsView.CacheModeFlag.CacheBackground);q.setMouseTracking(True);q.viewport().setMouseTracking(True);q.viewport()._ac_wrapper=weakref.ref(self);q.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        q.verticalScrollBar().valueChanged.connect(lambda *_:self._scroll_changed());return q
    def enable_gpu49(self):
        """Switch the main scene viewport only when Qt can create a GL context."""
        if G.QGuiApplication.platformName() in ('offscreen','minimal','vnc'):return False
        try:
            from PySide6.QtOpenGLWidgets import QOpenGLWidget
            context=G.QOpenGLContext()
            if not context.create() or not context.isValid():return False
            surface=G.QOffscreenSurface();surface.setFormat(context.format());surface.create()
            if not surface.isValid() or not context.makeCurrent(surface):return False
            context.doneCurrent()
            viewport=QOpenGLWidget()
            viewport.setFormat(context.format())
            viewport._ac_wrapper=weakref.ref(self)
            self.q.setViewport(viewport)
            viewport.setMouseTracking(True)
            self.q.setViewportUpdateMode(W.QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
            # The map background is a solid brush. Avoid an extra viewport-sized
            # pixmap and its composite on every full OpenGL repaint.
            self.q.setCacheMode(W.QGraphicsView.CacheModeFlag.CacheNone)
            self.opengl_viewport = True
            return True
        except Exception:
            return False

    def configure(self,cnf=None,**kw):
        super().configure(cnf,**kw)
        if 'bg' in kw or 'background' in kw:self.q.setBackgroundBrush(G.QColor(kw.get('bg',kw.get('background'))))
        if 'scrollregion' in kw and kw['scrollregion']:
            x0,y0,x1,y1=kw['scrollregion'];self.scene.setSceneRect(x0,y0,max(1,x1-x0),max(1,y1-y0));self._scroll_changed()
        if 'yscrollcommand' in kw:self._scroll_changed()
    def _scroll_changed(self):
        callback=self._options.get('yscrollcommand')
        if callable(callback):callback(*self.yview())
    def _resized(self):
        if not self._embedded and not self.__dict__.get('_world_mode21'):self.scene.setSceneRect(0,0,max(1,self.q.viewport().width()),max(1,self.q.viewport().height()))
    def enable_world21(self):
        if self.__dict__.get('_world_mode21'):return
        self._world_mode21=True;self._overlay_root21=W.QGraphicsRectItem();self._grid_root21=W.QGraphicsRectItem()
        for root,z in [(self._overlay_root21,1e9),(self._grid_root21,-1e9)]:root.setFlag(W.QGraphicsItem.GraphicsItemFlag.ItemHasNoContents,True);root.setZValue(z);self.scene.addItem(root)
    def camera21(self,origin,scale):
        self.enable_world21()
        w,h=max(1,self.q.viewport().width()),max(1,self.q.viewport().height())
        angle=getattr(self,'rotation21_2',0.)
        a,b=math.cos(angle)*scale,math.sin(angle)*scale
        transform=G.QTransform(a,b,b,-a,origin[0],origin[1])
        desired,_=transform.inverted()
        rect=desired.mapRect(C.QRectF(0,0,w,h))
        horizontal=self.q.horizontalScrollBar()
        vertical=self.q.verticalScrollBar()
        if self.q.sceneRect()!=rect:self.q.setSceneRect(rect)
        if self.q.transform()!=transform:self.q.setTransform(transform)
        if horizontal.value():horizontal.setValue(0)
        if vertical.value():vertical.setValue(0)
        inverse,_=self.q.viewportTransform().inverted()
        if self._overlay_root21.transform()!=inverse:self._overlay_root21.setTransform(inverse)
        if self._grid_root21.transform()!=inverse:self._grid_root21.setTransform(inverse)
        self._maybe_refresh_tile()
    def enable_tile_cache(self,enabled):
        """Opt-in raster cache: replace vector repaint on pan with one pixmap."""
        self._tile_enabled=bool(enabled);self._tile_world=None;self._tile_scale=None
        if enabled:
            self.enable_world21()
            if not hasattr(self,'_tile_item'):
                self._tile_item=W.QGraphicsPixmapItem();self._tile_item.setZValue(5e8);self.scene.addItem(self._tile_item)
            if not hasattr(self,'_tile_filter'):
                self._tile_filter=_TileEventFilter(self);self.q.viewport().installEventFilter(self._tile_filter)
            self._overlay_root21.setVisible(False);self._grid_root21.setVisible(False);self.refresh_tile(force=True)
        else:
            if getattr(self,'_tile_item',None):self._tile_item.setVisible(False)
            if hasattr(self,'_overlay_root21'):self._overlay_root21.setVisible(True)
            if hasattr(self,'_grid_root21'):self._grid_root21.setVisible(True)
    def invalidate_tiles(self):
        self._tile_world=None;self._tile_scale=None
    def _maybe_refresh_tile(self):
        if not getattr(self,'_tile_enabled',False) or getattr(self,'_interacting',False):return
        scale=getattr(self,'_tile_scale',None);cur=self.q.transform().m11()
        self.refresh_tile(force=(scale is None or abs(cur-scale)>abs(scale)*0.04))
    def refresh_tile(self,force=False):
        if not getattr(self,'_tile_enabled',False) or getattr(self,'_interacting',False):return
        from tile_cache import render_rect
        w,h=max(1,self.q.viewport().width()),max(1,self.q.viewport().height())
        inv,_=self.q.viewportTransform().inverted();view=inv.mapRect(C.QRectF(0,0,w,h))
        if not force and self._tile_world is not None and self._tile_world.contains(view):return
        ext=view.adjusted(-view.width()*0.5,-view.height()*0.5,view.width()*0.5,view.height()*0.5)
        px_w=max(1,int(round(ext.width()/view.width()*w)));px_h=max(1,int(round(ext.height()/view.height()*h)))
        self._tile_item.setVisible(False)
        old_rect=self.scene.sceneRect();self.scene.setSceneRect(ext)
        try:
            image=render_rect(self.scene,ext,px_w,px_h)
        finally:
            self.scene.setSceneRect(old_rect)
        if image.isNull():return
        self._tile_item.setPixmap(G.QPixmap.fromImage(image))
        self._tile_item.setPos(ext.left(),ext.top())
        self._tile_item.setTransform(G.QTransform().scale(ext.width()/px_w,ext.height()/px_h))
        self._tile_item.setVisible(True)
        self._overlay_root21.setVisible(False);self._grid_root21.setVisible(False)
        self._tile_world=ext;self._tile_scale=self.q.transform().m11()
    def _interact_start(self):
        """Show live vectors while the user zooms/pans/edits; the tile is stale."""
        if not getattr(self,'_tile_enabled',False) or self.__dict__.get('_interacting'):return
        self._interacting=True
        if getattr(self,'_tile_item',None):self._tile_item.setVisible(False)
        if hasattr(self,'_overlay_root21'):self._overlay_root21.setVisible(True)
        if hasattr(self,'_grid_root21'):self._grid_root21.setVisible(True)
    def _interact_end(self):
        self._interacting=False
        if getattr(self,'_tile_enabled',False):self.refresh_tile(force=True)
    def _create(self,kind,coords,**options):
        if len(coords)==1 and isinstance(coords[0],(list,tuple)):coords=coords[0]
        coords=list(coords);self._item_id+=1;i=self._item_id;self._z+=1
        if kind=='line' or kind=='polygon':q=W.QGraphicsPathItem()
        elif kind=='rectangle':q=W.QGraphicsRectItem()
        elif kind=='oval':q=W.QGraphicsEllipseItem()
        elif kind=='text':q=W.QGraphicsPathItem()
        elif kind=='image':q=W.QGraphicsPixmapItem()
        elif kind=='window':
            child=options['window'];child.q.setParent(None);q=self.scene.addWidget(child.q);self._embedded.append(i)
        else:raise ValueError('Unknown Qt canvas primitive: '+kind)
        if q.scene() is None:self.scene.addItem(q)
        if self.__dict__.get('_world_mode21') and kind!='window':
            tags=options.get('tags',());tags=(tags,) if isinstance(tags,str) else tags;q.setParentItem(self._grid_root21 if 'grid' in tags else self._overlay_root21)
        q.setZValue(self._z);self._items[i]=dict(q=q,type=kind,coords=coords,options={})
        self.itemconfigure(i,**options);self._geometry(i)
        self.apply_layer_opacity(self._items[i])
        return i
    def register_world(self,q,tags,kind='world'):
        self._item_id+=1;i=self._item_id;self._items[i]=dict(q=q,type=kind,coords=[],options={});self.itemconfigure(i,tags=tags);q.setVisible('map' not in tags or self._map_visible21 is not False)
        self.apply_layer_opacity(self._items[i])
        return i

    def apply_layer_opacity(self,record):
        tags=record['options'].get('tags',())
        if isinstance(tags,str):tags=(tags,)
        if record['type']=='window' or set(tags)&{'grid','scale14','north23','view_mode18','chart_f8_badge'}:
            return
        item=record['q']
        opacity=getattr(self,'layer_opacity_preview',None)
        if opacity is not None and record.get('combined_pavement_fill'):
            if 'original_brush' not in record:
                record['original_brush']=item.brush()
                item.setBrush(G.QBrush(Qt.BrushStyle.NoBrush))
        elif 'original_brush' in record:
            item.setBrush(record.pop('original_brush'))
        if opacity is None:
            if 'original_opacity' in record:item.setOpacity(record.pop('original_opacity'))
        else:
            record.setdefault('original_opacity',item.opacity())
            item.setOpacity(opacity)

    def set_layer_opacity_preview(self,opacity):
        self.layer_opacity_preview=opacity
        for record in self._items.values():self.apply_layer_opacity(record)

    def update_layer_opacity(self,identifier,opacity):
        record=self._items[identifier]
        if 'original_opacity' in record:record['original_opacity']=opacity
        elif record['q'].opacity()!=opacity:record['q'].setOpacity(opacity)
    def create_line(self,*coords,**kw):return self._create('line',coords,**kw)
    def create_polygon(self,*coords,**kw):return self._create('polygon',coords,**kw)
    def create_rectangle(self,*coords,**kw):return self._create('rectangle',coords,**kw)
    def create_oval(self,*coords,**kw):return self._create('oval',coords,**kw)
    def create_text(self,*coords,**kw):return self._create('text',coords,**kw)
    def create_image(self,*coords,**kw):return self._create('image',coords,**kw)
    def create_window(self,*coords,**kw):return self._create('window',coords,**kw)
    def _matching(self,target):
        if target=='all':return list(self._items)
        if isinstance(target,int):return [target] if target in self._items else []
        return list(self._tags.get(str(target),set()))
    def _geometry(self,i):
        record=self._items[i];q=record['q'];kind=record['type'];coords=record['coords'];p=record['options']
        if kind in ('world','world_group'):return
        if kind in ('line','polygon'):
            path=G.QPainterPath()
            if len(coords)>=2:
                path.moveTo(coords[0],coords[1])
                for x,y in zip(coords[2::2],coords[3::2]):path.lineTo(x,y)
                if kind=='polygon':path.closeSubpath()
                if p.get('arrow') in ('last','both') and len(coords)>=4:
                    x,y=coords[-2:];angle=math.atan2(y-coords[-3],x-coords[-4]);length=9;width=4;points=[C.QPointF(x,y),C.QPointF(x-length*math.cos(angle)+width*math.sin(angle),y-length*math.sin(angle)-width*math.cos(angle)),C.QPointF(x-length*math.cos(angle)-width*math.sin(angle),y-length*math.sin(angle)+width*math.cos(angle))];path.addPolygon(G.QPolygonF(points));path.closeSubpath()
            q.setPath(path)
        elif kind in ('rectangle','oval') and len(coords)>=4:
            x0,y0,x1,y1=coords[:4];q.setRect(C.QRectF(C.QPointF(x0,y0),C.QPointF(x1,y1)).normalized())
        elif kind in ('text','image') and len(coords)>=2:
            box=q.boundingRect();anchor=p.get('anchor','center');dx=0 if anchor in ('w','nw','sw') else box.width() if anchor in ('e','ne','se') else box.width()/2;dy=0 if anchor in ('n','nw','ne') else box.height() if anchor in ('s','sw','se') else box.height()/2;q.setTransformOriginPoint(box.center());q.setRotation(-float(p.get('angle',0)));q.setPos(coords[0]-dx-box.left(),coords[1]-dy-box.top())
        elif kind=='window':
            if len(coords)>=2:q.setPos(coords[0],coords[1])
            child=p['window'];width=float(p.get('width',max(1,child.q.sizeHint().width())));height=float(p.get('height',0)) or max(1,child.q.sizeHint().height());q.resize(width,height);child.q.show()
    def itemconfigure(self,target,cnf=None,**kw):
        if cnf:kw.update(cnf)
        if target=='map' and set(kw)=={'state'}:
            visible=kw['state']!='hidden'
            if self._map_visible21==visible and not self._map_visibility_dirty21:return
            self._map_visible21=visible;self._map_visibility_dirty21=False
        elif 'state' in kw:self._map_visibility_dirty21=True
        for i in self._matching(target):
            record=self._items[i];q=record['q'];old=record['options'];kind=record['type']
            if not shiboken6.isValid(q):continue
            if 'tags' in kw:
                for tag in old.get('tags',()):self._tags[tag].discard(i)
                tags=kw['tags'];tags=(tags,) if isinstance(tags,str) else tuple(tags)
                for tag in tags:self._tags[tag].add(i)
                kw=dict(kw,tags=tags)
            old.update(kw)
            if 'state' in kw:q.setVisible(kw['state']!='hidden')
            if kind in ('line','polygon','rectangle','oval'):
                color=old.get('fill') if kind=='line' else old.get('outline');color=color or ''
                pen=G.QPen(G.QColor(color),max(.01,float(old.get('width',1)))) if color else G.QPen(Qt.PenStyle.NoPen);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin if old.get('joinstyle','round')=='round' else Qt.PenJoinStyle.MiterJoin);pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                if old.get('dash'):
                    dash=old['dash'];dash=([4,3] if isinstance(dash,str) else list(dash));width=max(.01,pen.widthF());pen.setDashPattern([max(.01,float(x)/width) for x in dash]);pen.setDashOffset(float(old.get('dashoffset',0))/width)
                q.setPen(pen)
                fill=old.get('fill') if kind!='line' or old.get('arrow') else None
                if fill:
                    color=G.QColor(fill)
                    if 'fill_alpha' in old:color.setAlphaF(old['fill_alpha'])
                    q.setBrush(G.QBrush(color))
                else:q.setBrush(G.QBrush(Qt.BrushStyle.NoBrush))
            elif kind=='text':
                path=G.QPainterPath()
                path.addText(0,0,font(old.get('font')),str(old.get('text','')))
                box=path.boundingRect()
                if old.get('text_height_px') and not box.isEmpty():
                    scale=old['text_height_px']/box.height()
                    stretch=old.get('text_width_px',box.width()*scale)/box.width()
                    path=G.QTransform.fromScale(stretch,scale).map(path)
                q.setPath(path)
                pen=G.QPen(G.QColor(old['outline']),old.get('outline_width',1)) if old.get('outline') else G.QPen(Qt.PenStyle.NoPen)
                q.setPen(pen)
                q.setBrush(G.QBrush(G.QColor(old.get('fill','#263748'))))
            elif kind=='image' and old.get('image'):q.setPixmap(old['image'].pixmap)
            if kind not in ('world','world_group'):self._geometry(i)
    itemconfig=itemconfigure
    def itemcget(self,target,key):
        ids=self._matching(target);return self._items[ids[0]]['options'].get(key,'') if ids else ''
    def coords(self,target,*coords):
        ids=self._matching(target)
        if not ids:return []
        if not coords:return list(self._items[ids[0]]['coords'])
        coords=list(coords[0]) if len(coords)==1 and isinstance(coords[0],(list,tuple)) else list(coords)
        for i in ids:self._items[i]['coords']=coords;self._geometry(i)
    def move(self,target,dx,dy):
        for i in self._matching(target):
            r=self._items[i];r['coords']=[x+(dx if n%2==0 else dy) for n,x in enumerate(r['coords'])]
            if r['type']=='world' and self.__dict__.get('_world_mode21'):
                inverse,_=self.q.viewportTransform().inverted();delta=inverse.map(C.QPointF(dx,dy))-inverse.map(C.QPointF());r['q'].moveBy(delta.x(),delta.y())
            elif r['type'].startswith('world'):r['q'].moveBy(dx,dy)
            else:self._geometry(i)
    def delete(self,*targets):
        for target in targets:
            for i in self._matching(target):
                record=self._items.pop(i,None)
                if not record:continue
                for tag in record['options'].get('tags',()):self._tags[tag].discard(i)
                q=record['q']
                if shiboken6.isValid(q) and q.scene():self.scene.removeItem(q)
    def find_all(self):return tuple(self._items)
    def find_withtag(self,tag):return tuple(self._matching(tag))
    def find_overlapping(self,x0,y0,x1,y1):
        box=C.QRectF(x0,y0,x1-x0,y1-y0)
        if self.__dict__.get('_world_mode21'):inverse,_=self.q.viewportTransform().inverted();box=inverse.mapRect(box)
        hits=set(self.scene.items(box));return tuple(i for i,r in self._items.items() if r['q'] in hits)
    def gettags(self,target):
        ids=self._matching(target);return self._items[ids[0]]['options'].get('tags',()) if ids else ()
    def addtag_withtag(self,tag,target):
        for i in self._matching(target):self.itemconfigure(i,tags=self.gettags(i)+(tag,))
    def dtag(self,target,tag=None):
        for i in self._matching(target):self.itemconfigure(i,tags=tuple(t for t in self.gettags(i) if t!=(tag or target)))
    def type(self,target):
        ids=self._matching(target);return self._items[ids[0]]['type'] if ids else ''
    def bbox(self,*targets,visible_only=False):
        box=None
        for target in targets or ('all',):
            for i in self._matching(target):
                q=self._items[i]['q']
                if shiboken6.isValid(q) and (not visible_only or q.isVisible()):
                    bounds=(q.deviceTransform(self.q.viewportTransform()).mapRect(q.boundingRect())
                            if self.__dict__.get('_world_mode21') else q.sceneBoundingRect())
                    box=bounds if box is None else box.united(bounds)
        return (box.left(),box.top(),box.right(),box.bottom()) if box is not None else None
    def tag_raise(self,target,above=None):
        ids=sorted(self._matching(target),key=lambda i:self._items[i]['q'].zValue());others=self._matching(above) if above is not None else [];base=max((self._items[i]['q'].zValue() for i in others),default=self._z)+1
        for n,i in enumerate(ids):self._items[i]['q'].setZValue(base+n*.00001)
        self._z=max(self._z,base+1)
    def tag_lower(self,target,below=None):
        ids=sorted(self._matching(target),key=lambda i:self._items[i]['q'].zValue());others=self._matching(below) if below is not None else [];base=min((self._items[i]['q'].zValue() for i in others),default=-1000)-1
        for n,i in enumerate(ids):self._items[i]['q'].setZValue(base+n*.00001)
    def tag_bind(self,target,sequence,callback):self.bind(sequence,callback,add='+')
    def canvasx(self,x):return self.q.mapToScene(int(x),0).x()
    def canvasy(self,y):return self.q.mapToScene(0,int(y)).y()

class _TileEventFilter(C.QObject):
    """Raster-tile interaction policy.

    While the pointer is active (press/move/release/wheel) the canvas shows the
    live vector items; once it has been idle for a moment the cached tile is
    rebuilt for the new camera. Raw events are also translated into portable
    ``Gesture`` intents so a touch backend can emit the same objects later.
    """
    def __init__(self,canvas):
        super().__init__(canvas.q)
        self.canvas=canvas;self._last=None
        self.timer=C.QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(180)
        self.timer.timeout.connect(self._idle)
    def eventFilter(self,obj,event):
        kind=event.type()
        if kind in (C.QEvent.Type.Wheel,C.QEvent.Type.MouseButtonPress,C.QEvent.Type.MouseButtonDblClick,
                    C.QEvent.Type.MouseMove,C.QEvent.Type.MouseButtonRelease):
            self.canvas._interact_start();self.timer.start()
            try:self._gesture(kind,event)
            except Exception:pass
        return False
    def _gesture(self,kind,event):
        handler=getattr(self.canvas,'gesture_handler',None)
        if handler is None:return
        point=event.position().toPoint() if hasattr(event,'position') else event.pos()
        world=self.canvas.q.mapToScene(point)
        if kind==C.QEvent.Type.Wheel:
            steps=(event.angleDelta().y()/120.0) if hasattr(event,'angleDelta') else 0.
            handler(Gesture(GestureType.WHEEL,world_x=world.x(),world_y=world.y(),scale=1.15**steps));return
        last=self._last
        if last is not None and kind==C.QEvent.Type.MouseMove:
            dx,dy=world.x()-last[0],world.y()-last[1]
            if dx or dy:handler(Gesture(GestureType.PAN,world_x=world.x(),world_y=world.y(),dx=dx,dy=dy))
        self._last=(world.x(),world.y())
    def _idle(self):self.canvas._interact_end()
