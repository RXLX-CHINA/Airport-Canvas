"""Dependency-free vector pavement clipping and intersection fillets.

All geometry is computed in metres, independently of viewport zoom.
Runway rectangles are subtracted from taxi pavement, never from guidance.
"""
import math
DEFAULT_WIDEN_RATIO = 125.
DEFAULT_WIDEN_TAPER = 0.
DEFAULT_MIN_WIDEN_TAPER = 8.
MIN_FORK_ANGLE = math.radians(5.)
ACUTE_FORK_ANGLE = math.radians(45.)
from functools import lru_cache
import scene_geometry as g

def offset(points,value):
    out=[]
    for i,p in enumerate(points):
        before=g.unit(points[max(0,i-1)],p) if i else g.unit(p,points[1])
        after=g.unit(p,points[i+1]) if i<len(points)-1 else before
        a=[p[0]-before[1]*value,p[1]+before[0]*value]
        b=[p[0]-after[1]*value,p[1]+after[0]*value]
        hit=line_intersection(a,before,b,after)
        out.append(hit if hit and g.distance(hit,p)<max(.01,abs(value)*4) else [(a[0]+b[0])/2,(a[1]+b[1])/2])
    return out

def corridor_parts(points,width):
    ring=offset(points,width/2)+list(reversed(offset(points,-width/2)))
    if len(points)<3:return [ring]
    from geometry11 import LineString,Polygon,polygons
    if Polygon(ring).is_valid:return [ring]
    # When the inside radius collapses, the swept footprint has no inside
    # offset loop. Rebuild the outline from the path instead of polygonizing
    # the intersecting offset segments into phantom islands.
    swept=LineString(points).buffer(width/2,cap_style=2,join_style=1)
    return [[list(q) for q in part.exterior.coords][:-1] for part in polygons(swept)]

def corridor(points,width):
    """Return the main outline for callers that consume one ring."""
    return max(corridor_parts(points,width),key=lambda ring:abs(area(ring)),default=[])

def area(poly):return sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(poly,poly[1:]+poly[:1]))/2

def halfplane(poly,a,b,keep_inside=True):
    if not poly:return []
    def value(p):return (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0])
    sign=1 if keep_inside else -1;result=[]
    previous=poly[-1];v0=value(previous)*sign
    for current in poly:
        v1=value(current)*sign
        if (v0>=-1e-9)!=(v1>=-1e-9):
            t=v0/(v0-v1)
            result.append([previous[0]+t*(current[0]-previous[0]),previous[1]+t*(current[1]-previous[1])])
        if v1>=-1e-9:result.append(list(current))
        previous=current;v0=v1
    return result if len(result)>=3 and abs(area(result))>1e-8 else []

def subtract_convex(poly,clip):
    """Partition polygon outside a convex clip into non-overlapping pieces."""
    clip=list(clip) if area(clip)>0 else list(reversed(clip));remaining=list(poly);result=[]
    for a,b in zip(clip,clip[1:]+clip[:1]):
        # Skip both halfplane walks only for a strict one-sided result.
        # Keep the original edge order, partition and tolerance-band handling.
        ax,ay=a;dx,dy=b[0]-ax,b[1]-ay
        values=[dx*(q[1]-ay)-dy*(q[0]-ax) for q in remaining]
        if not values:break
        if min(values)>1e-9 or max(values)<-1e-9:
            if len(remaining)<3 or abs(area(remaining))<=1e-8:break
            if values[0]<0:
                result.append([list(q) for q in remaining])
                break
            continue
        outside=halfplane(remaining,a,b,False)
        if outside:result.append(outside)
        remaining=halfplane(remaining,a,b,True)
        if not remaining:break
    return result

def exclude_runways(poly,runways):
    pieces=[poly]
    for r in runways:
        clip=g.rectangle(r['points'],r['props']['width'])
        pieces=[piece for p in pieces for piece in subtract_convex(p,clip)]
    return pieces

def circle_arc(center,start,end,steps=30):
    a=math.atan2(start[1]-center[1],start[0]-center[0]);b=math.atan2(end[1]-center[1],end[0]-center[0])
    delta=(b-a+math.pi)%(2*math.pi)-math.pi;r=g.distance(center,start)
    return [[center[0]+r*math.cos(a+delta*i/steps),center[1]+r*math.sin(a+delta*i/steps)] for i in range(steps+1)]

def line_intersection(p,u,q,v):
    den=u[0]*v[1]-u[1]*v[0]
    if abs(den)<1e-9:return None
    d=(q[0]-p[0],q[1]-p[1]);t=(d[0]*v[1]-d[1]*v[0])/den
    return [p[0]+t*u[0],p[1]+t*u[1]]

def corner_patch(center,ua,ub,half_a,half_b,radius):
    """Concave pavement corner bounded by two outward rays and tangent arc."""
    na=(-ua[1],ua[0]);nb=(-ub[1],ub[0])
    # Pick offset edge of each arm facing the other arm.
    sa=1 if na[0]*ub[0]+na[1]*ub[1]>0 else -1
    sb=1 if nb[0]*ua[0]+nb[1]*ua[1]>0 else -1
    pa=[center[0]+na[0]*half_a*sa,center[1]+na[1]*half_a*sa]
    pb=[center[0]+nb[0]*half_b*sb,center[1]+nb[1]*half_b*sb]
    c=line_intersection(pa,ua,pb,ub)
    if c is None:return None
    dot=max(-.99999,min(.99999,ua[0]*ub[0]+ua[1]*ub[1]));angle=math.acos(dot)
    if angle<math.radians(15) or angle>math.radians(165):return None
    tangent=radius/math.tan(angle/2)
    a=[c[0]+ua[0]*tangent,c[1]+ua[1]*tangent];b=[c[0]+ub[0]*tangent,c[1]+ub[1]*tangent]
    bis=(ua[0]+ub[0],ua[1]+ub[1]);size=math.hypot(*bis)
    cc=[c[0]+bis[0]/size*radius/math.sin(angle/2),c[1]+bis[1]/size*radius/math.sin(angle/2)]
    arc=circle_arc(cc,a,b)
    # Extend the hidden tangent edges into each adjoining corridor. The
    # exposed arc stays unchanged, while independently sampled faces overlap.
    overlap=.025
    def inset(point,normal,side):
        return [point[k]-normal[k]*side*overlap for k in (0,1)]
    welds=[[c,a,inset(a,na,sa),inset(c,na,sa)],
           [c,b,inset(b,nb,sb),inset(c,nb,sb)]]
    return dict(polygon=[c]+arc,arc=arc,corner=c,welds=welds)

def shoulder_width(kind,props,default=0.):
    return 0. if kind=='APRON_TAXIWAY' else props.get('shoulder',default)


def _scope(scene):
    return getattr(scene,'_derived_scope',None) if scene._transaction_depth else None

def route_objects(scene):
    cache=getattr(scene,'_route_cache',None)
    if cache and cache[0]==scene.revision and not scene._transaction_depth:return cache[1]
    scope=_scope(scene)
    if scope is not None and 'route_objects' in scope:return scope['route_objects']
    routes={k:a for k,a in scene.assets.items() if a['kind'] in ('RUNWAY','TAXIWAY','APRON_TAXIWAY','STAND_TAXILANE')}
    for mid,m in scene.movements.items():
        if m.get('legacy_attachment') or not m.get('pavement_visible',True):continue
        if m['role'] in ('STAND_ENTRY','PUSHBACK'):
            a=scene.assets[m['from']['asset']];b=scene.assets[m['to']['asset']]
            if a['props'].get('parent_id') and a['props'].get('parent_id')==b['props'].get('parent_id'):continue
        points=scene.movement_path(mid)
        if g.length(points)<.1:continue
        routes[mid]=dict(id=mid,name=m['name'],kind=m.get('taxiway_kind39','TAXIWAY'),points=points,props=dict(width=m['width'],shoulder=m.get('shoulder',7.5),fillet_radius=m.get('fillet_radius',25),turn_radius=m.get('turn_radius',25)))
    if not scene._transaction_depth:scene._route_cache=(scene.revision,routes)
    elif scope is not None:scope['route_objects']=routes
    return routes

@lru_cache(maxsize=512)
def _crossing_segments(points):
    from geometry11 import STRtree
    from shapely.geometry import box
    segments, envelopes = [], []
    station = 0.
    for p, q in zip(points, points[1:]):
        length = g.distance(p,q)
        # Match the endpoint tolerance of scene_geometry.crossing.
        margin = length * 1e-9 + 1e-10
        envelopes.append((min(p[0],q[0])-margin,min(p[1],q[1])-margin,
                          max(p[0],q[0])+margin,max(p[1],q[1])+margin))
        segments.append((p,q,station))
        station += length
    return segments,envelopes,STRtree([box(*bounds) for bounds in envelopes]) if len(segments)>8 else None


def crossings(scene):
    from geometry11 import STRtree
    from shapely.geometry import box
    cache=getattr(scene,'_cross_cache',None)
    if cache and cache[0]==scene.revision and not scene._transaction_depth:return cache[1]
    scope=_scope(scene)
    if scope is not None and 'crossings' in scope:return scope['crossings']
    routes=list(route_objects(scene).values())
    boxes={a['id']:(min(p[0] for p in a['points']),min(p[1] for p in a['points']),max(p[0] for p in a['points']),max(p[1] for p in a['points'])) for a in routes}
    found=[]
    bindings={}
    for movement in scene.movements.values():
        if movement.get('legacy_attachment'):
            names=frozenset(movement[side]['asset'] for side in ('from','to'))
            bindings.setdefault(names,[]).append(movement)
    endpoint_tolerance=.02
    route_indices={route['id']:index for index,route in enumerate(routes)}
    route_tree=STRtree([box(*boxes[route['id']]) for route in routes]) if len(routes)>128 else None
    linked_indices={}
    for pair in bindings:
        if len(pair)==2 and pair.issubset(route_indices):
            first,second=sorted(route_indices[aid] for aid in pair)
            linked_indices.setdefault(first,set()).add(second)
    indexes={}
    for i,a in enumerate(routes):
        x0,y0,x1,y1=boxes[a['id']]
        candidates=range(i+1,len(routes))
        if route_tree is not None:
            nearby=set(route_tree.query(box(x0-endpoint_tolerance,y0-endpoint_tolerance,
                                            x1+endpoint_tolerance,y1+endpoint_tolerance)))
            nearby.update(linked_indices.get(i,()))
            candidates=sorted(j for j in nearby if j>i)
        for index in candidates:
            b=routes[index]
            if a['kind']==b['kind']=='RUNWAY':continue
            x0,y0,x1,y1=boxes[a['id']];xx0,yy0,xx1,yy1=boxes[b['id']]
            linked=bindings.get(frozenset((a['id'],b['id'])),())
            if not linked and (x1+endpoint_tolerance<xx0 or xx1+endpoint_tolerance<x0
                               or y1+endpoint_tolerance<yy0 or yy1+endpoint_tolerance<y0):continue
            for route in (a,b):
                if route['id'] not in indexes:
                    indexes[route['id']]=_crossing_segments(tuple(map(tuple,route['points'])))
            first_segments,envelopes,_=indexes[a['id']]
            second_segments,_,tree= indexes[b['id']]
            pair=[]
            for (p,q,oa),envelope in zip(first_segments,envelopes):
                candidates=range(len(second_segments)) if tree is None else sorted(tree.query(box(*envelope)))
                for index in candidates:
                    r,s,ob=second_segments[index]
                    hit=g.crossing(p,q,r,s)
                    if hit is not None and not any(g.distance(hit,x['point'])<.2 for x in pair):
                        attached=False
                        for first,other in ((a,b),(b,a)):
                            if first['id'] in scene.movements:
                                m=scene.movements[first['id']]
                                if other['id'] in (m['from']['asset'],m['to']['asset']) and min(g.distance(hit,first['points'][0]),g.distance(hit,first['points'][-1]))<1:attached=True
                        if not attached:
                            pair.append(dict(point=hit,assets=[a['id'],b['id']],stations=[oa+g.distance(p,hit),ob+g.distance(r,hit)],tangents=[g.unit(p,q),g.unit(r,s)]))
            if a['id'] in scene.assets and b['id'] in scene.assets:
                def add_contact(stations,limit,child_index=None):
                    poses=[g.at(route['points'],station) for route,station in zip((a,b),stations)]
                    if g.distance(poses[0][0],poses[1][0])>limit:return
                    point=poses[1-child_index][0] if child_index is not None else poses[0][0]
                    if any(g.distance(point,j['point'])<.2 for j in pair):return
                    pair.append(dict(point=point,assets=[a['id'],b['id']],stations=stations,
                                     tangents=[pose[1] for pose in poses],endpoint_contact62=True))
                for link in linked:
                    ports={link[k]['asset']:link[k] for k in ('from','to')}
                    child=0 if link['to']['asset']==a['id'] else 1
                    stations=[ports[route['id']]['station'] for route in (a,b)]
                    length=g.length((a,b)[child]['points'])
                    if min(stations[child],length-stations[child])<=.15:
                        add_contact(stations,.25,child)
                for index,(route,other) in enumerate(((a,b),(b,a))):
                    length=g.length(route['points'])
                    for station,point in ((0.,route['points'][0]),(length,route['points'][-1])):
                        distance,target,_=g.project(other['points'],point)
                        if distance>endpoint_tolerance:continue
                        stations=[station,target] if index==0 else [target,station]
                        add_contact(stations,endpoint_tolerance,index)
            pair.sort(key=lambda x:x['stations'][0])
            for idx,item in enumerate(pair):item['id']='J:'+a['id']+':'+b['id']+':'+str(idx);found.append(item)
    if not scene._transaction_depth:scene._cross_cache=(scene.revision,found)
    elif scope is not None:scope['crossings']=found
    return found

def junction_arm(points,station,sign,half_width=0.):
    """Find the outward tangent and usable reach before the offset edge bends."""
    end=0. if sign<0 else g.length(points)
    path=g.subpath(points,station,end)
    origin=path[0]
    previous=origin
    heading=None
    reach=0.
    for point in path[1:]:
        length=g.distance(previous,point)
        if length<1e-6:continue
        direction=g.unit(previous,point)
        if heading is None:heading=direction
        cosine=max(-1.,min(1.,sum(x*y for x,y in zip(heading,direction))))
        angle=math.acos(cosine)
        if angle>math.radians(10):
            # The inside edge of a miter turns before the centreline vertex.
            setback=half_width*math.tan(min(angle,math.radians(170))/2)
            return heading,max(0.,reach-setback)
        drift=abs((point[0]-origin[0])*heading[1]-(point[1]-origin[1])*heading[0])
        if drift>.15:
            prior=abs((previous[0]-origin[0])*heading[1]-(previous[1]-origin[1])*heading[0])
            return heading,reach+length*max(0.,(.15-prior)/(drift-prior))
        reach+=length
        previous=point
    return heading or (1.,0.),reach


def rapid_junction(scene,a,b):
    for route,other in ((a,b),(b,a)):
        if route['props'].get('rapid_exit') or route['props'].get('rapid_drawn_axis56'):
            if other['kind']=='RUNWAY':return 'runway',route
            if other['kind'] in ('TAXIWAY','APRON_TAXIWAY','STAND_TAXILANE'):
                return 'taxi',route
    return None,None


def rapid_runway_fillets(runway,points,station,width,shoulder=0.,outer=False):
    """Round the pavement edges where an exit emerges from the runway."""
    start,end=runway['points']
    axis=g.unit(start,end)
    normal=(-axis[1],axis[0])
    runway_half=runway['props']['width']/2
    if outer:runway_half+=shoulder_width('RUNWAY',runway['props'])
    half=width/2+(shoulder if outer else 0.)
    total=g.length(points)
    patches=[]
    for far in (0.,total):
        if abs(far-station)<.01:continue
        path=g.subpath(points,station,far)
        for runway_side in (-1,1):
            outward=[runway_side*n for n in normal]
            edge_start,edge_end=([p[k]+outward[k]*runway_half for k in (0,1)] for p in (start,end))
            for side in (-1,1):
                edge=offset(path,side*half)
                distance=0.
                for p,q in zip(edge,edge[1:]):
                    hit=g.crossing(p,q,edge_start,edge_end)
                    if hit is not None and sum((q[k]-p[k])*outward[k] for k in (0,1))>1e-8:
                        contact=distance+g.distance(p,hit)
                        break
                    distance+=g.distance(p,q)
                else:continue
                tangent,reach=junction_arm(edge,contact,1)
                # Choose the runway direction facing away from the taxi corridor.
                taxi_outward=(-side*tangent[1],side*tangent[0])
                direction=1 if sum(x*y for x,y in zip(axis,taxi_outward))>0 else -1
                ray=[direction*x for x in axis]
                runway_reach=g.distance(hit,edge_end if direction>0 else edge_start)
                # Prefer a broad radius, but keep both tangent points local.
                limits=(min(runway_reach,2*width),min(reach,2*width))
                dot=max(-1.,min(1.,sum(x*y for x,y in zip(ray,tangent))))
                radius=min(max(60.,2*width),min(limits)*math.tan(math.acos(dot)/2))
                if radius<.5:continue
                patch=corner_patch(hit,ray,tangent,0.,0.,radius)
                if patch:
                    # The sampled taxi edge can drift slightly from its local tangent.
                    tip=patch['arc'][-1]
                    reach=g.distance(hit,tip)
                    actual=g.at(edge,min(g.length(edge),contact+reach))[0]
                    inset=[actual[k]-.2*taxi_outward[k] for k in (0,1)]
                    inner=[hit[k]-.2*taxi_outward[k] for k in (0,1)]
                    patch['welds'].append([hit,tip,inset,inner])
                    patches.append(patch)
    return patches


def is_taxi_fork(routes,stations):
    return (all(route['kind'] in ('TAXIWAY','APRON_TAXIWAY','STAND_TAXILANE') for route in routes)
            and sum(min(station,g.length(route['points'])-station)<.1
                    for route,station in zip(routes,stations))==1)


def _rounded_edges(edges,sides,halves,radius):
    from geometry11 import LineString,Polygon,parts
    lines=[LineString(edge) for edge in edges]
    contacts=parts(lines[0].intersection(lines[1]),('Point',))
    if not contacts:return None
    # Use the first breakout. If either arm runs out before it, there is no corner to fill.
    stations,contact=min(((tuple(line.project(hit) for line in lines),hit) for hit in contacts),
                         key=lambda row:sum(row[0]))
    corner=list(contact.coords[0])
    tangents=[g.at(edge,min(line.length,station+.001))[1]
              for edge,line,station in zip(edges,lines,stations)]
    angle=math.acos(max(-1.,min(1.,sum(x*y for x,y in zip(*tangents)))))
    if not MIN_FORK_ANGLE<=angle<math.radians(165):return None
    # Limit the extension along the live edges even when their angle is very small.
    room=min(radius/math.tan(angle/2),6*min(halves),
             *(line.length-station for line,station in zip(lines,stations)))
    for fraction in (1.,.75,.5,.25,.125):
        reach=room*fraction
        if reach<.5:return None
        ends=[min(line.length,station+reach) for line,station in zip(lines,stations)]
        sides_at_toe=[g.subpath(edge,station,end) for edge,station,end in zip(edges,stations,ends)]
        tips=[path[-1] for path in sides_at_toe]
        tangents=[g.at(edge,end)[1] for edge,end in zip(edges,ends)]
        chord=g.distance(*tips)
        handle=min(4/3*math.tan((math.pi-angle)/4)*reach*math.tan(angle/2),.7*chord)
        arc=g.cubic(tips[0],tips[1],[-x for x in tangents[0]],tangents[1],handle,steps=32)
        ring=[corner,*sides_at_toe[0][1:],*arc[1:-1],*reversed(sides_at_toe[1][1:])]
        shape=Polygon(ring)
        if not shape.is_valid or shape.area<.02:continue
        welds=[]
        for path,side in zip(sides_at_toe,sides):
            welds.extend([p,q,*reversed(offset([p,q],-.025*side))]
                         for p,q in zip(path,path[1:]) if g.distance(p,q)>1e-6)
        return dict(polygon=ring,arc=arc,corner=corner,welds=welds,radius=reach*math.tan(angle/2))
    return None


def acute_fork_patch(paths,halves,radius,widening=(),minimum=DEFAULT_MIN_WIDEN_TAPER):
    """Fit the rounded corner to the actual edges, including a straight taper when possible."""
    from geometry11 import Polygon
    rays=[g.unit(*path[:2]) for path in paths]
    facing=1 if rays[0][0]*rays[1][1]-rays[0][1]*rays[1][0]>0 else -1
    sides=(facing,-facing)
    edges=[offset(path,side*half) for path,side,half in zip(paths,sides,halves)]
    base=_rounded_edges(edges,sides,halves,radius)
    if not base:return None
    for main,extra,preferred in widening:
        edge=edges[main]
        reach=g.project(edge,base['arc'][0 if main==0 else -1])[1]
        # A straight taper cannot use centreline distance around a bend:
        # its chord would fill the inside of the curve.
        _,room=junction_arm(edge,reach,1)
        if extra<=0 or room<minimum:continue
        for fraction in (1.,.75,.5,.25,.125):
            added=extra*fraction
            if added<.1:break
            taper=min(room,max(minimum,preferred or 20*added))
            if taper<max(minimum,4*added):continue
            end=reach+taper
            toe,_=g.at(edge,end)
            wide=offset(g.subpath(edge,0.,reach),sides[main]*added)
            tail=g.subpath(edge,end,g.length(edge))
            changed=list(edges)
            changed[main]=wide+[toe]+tail[1:]
            patch=_rounded_edges(changed,sides,halves,radius)
            if not patch:continue
            new_tip=patch['arc'][0 if main==0 else -1]
            end_wide=g.length(wide)+g.distance(wide[-1],toe)
            if g.project(changed[main],new_tip)[1]>=end_wide-.01:continue
            # Begin at the actual corner where the facing edges meet. Extending
            # the full-width strip back to the branch origin can expose a cap.
            start_wide=g.project(changed[main],patch['corner'])[1]
            start=g.project(edge,patch['corner'])[1]
            if start_wide>=end_wide-.01 or start>=end-.01:continue
            strip=g.subpath(changed[main],start_wide,end_wide)+list(
                reversed(offset(g.subpath(edge,start,end),-.025*sides[main])))
            if not Polygon(strip).is_valid:continue
            patch['welds'].append(strip)
            return dict(patch,widened=True,taper_length=taper)
    return base


def _junction_approach_rooms(scene,junction,routes,signs):
    from derived_cache import memo
    junctions=crossings(scene)

    def index():
        result={}
        for other in junctions:
            for aid,station in zip(other['assets'],other['stations']):
                result.setdefault(aid,[]).append((other['id'],station))
        return result

    stations=memo(scene,'widening_station_index',index,junctions)
    rooms=[]
    for route,station,sign in zip(routes,junction['stations'],signs):
        end=station if sign<0 else g.length(route['points'])-station
        rooms.append(min((gap for oid,position in stations.get(route['id'],())
                          if oid!=junction['id'] and .2<(gap:=(position-station)*sign)<end),
                         default=end))
    return rooms


def fillets(scene,junction,outer=False,*,edit_key=None,edit_radius=None):
    if edit_key is not None or edit_radius is not None:
        return _build_fillets(scene,junction,outer,edit_key=edit_key,edit_radius=edit_radius)
    from derived_cache import memo
    cache=memo(scene,'junction_fillets',dict)
    key=(junction['id'],outer)
    if key not in cache:
        cache[key]=_build_fillets(scene,junction,outer)
    return cache[key]


def _build_fillets(scene,junction,outer,*,edit_key=None,edit_radius=None):
    routes=route_objects(scene);a,b=[routes[k] for k in junction['assets']];r=min(a['props'].get('fillet_radius',25),b['props'].get('fillet_radius',25))
    pa,pb=a['props'],b['props'];shoulder=min(shoulder_width(a['kind'],pa),shoulder_width(b['kind'],pb))
    side,rapid=rapid_junction(scene,a,b)
    if side=='runway':
        if edit_key is not None:return []
        runway,index=(b,0) if rapid is a else (a,1)
        props=rapid['props']
        return rapid_runway_fillets(runway,rapid['points'],junction['stations'][index],
                                   props['width'],shoulder_width(rapid['kind'],props),outer)
    if side=='taxi':r=rapid['props'].get('reverse_surface_radius') or rapid['props'].get('reverse_join_radius') or r
    config=scene.data.get('junctions',{}).get(junction['id'],{})
    global_widen=scene.data.get('meta',{}).get('junction_widening',{})
    minimum=global_widen.get('minimum',DEFAULT_MIN_WIDEN_TAPER)
    widening_routes=[]
    choice=config.get('widen_main','AUTO')
    taxi_routes=all(route['kind'] in ('TAXIWAY','APRON_TAXIWAY','STAND_TAXILANE') for route in (a,b))
    if taxi_routes and global_widen.get('enabled',True):
        if choice in ('1','2'):
            widening_routes=[int(choice)-1]
        elif choice=='AUTO':
            for i,route in enumerate((a,b)):
                if route['props'].get('auto_junction_widen',True):
                    length=g.length(route['points'])
                    station=junction['stations'][i]
                    widening_routes.append((min(station,length-station)>1,length,i))
            widening_routes=[i for _,_,i in sorted(widening_routes,reverse=True)]
    wa=pa['width']/2+(shoulder_width(a['kind'],pa) if outer else 0)
    wb=pb['width']/2+(shoulder_width(b['kind'],pb) if outer else 0)
    patches=[]
    arms=[{sign:junction_arm(route['points'],station,sign,half)
           for sign in (-1,1)}
          for route,station,half in zip((a,b),junction['stations'],(wa,wb))]
    taxi_fork=is_taxi_fork((a,b),junction['stations'])
    for sa in (-1,1):
        for sb in (-1,1):
            key=f'{sa}:{sb}'
            if edit_key is not None and key!=edit_key:continue
            ua,reach_a=arms[0][sa];ub,reach_b=arms[1][sb]
            available=(reach_a,reach_b)
            default=min(pa.get('turn_radius',25),pb.get('turn_radius',25))
            selected=config.get('radius',default)
            if side=='taxi' and rapid['props'].get('reverse_join_radius'):
                default=selected=rapid['props']['reverse_join_radius']
            selected=config.get('guide_radii',{}).get(key,selected)
            surface_radius=config.get('surface_radii',{}).get(key,max(.5,r+selected-default))
            if edit_radius is not None:surface_radius=edit_radius
            candidate=max(.5,surface_radius-shoulder) if outer else surface_radius
            angle=math.acos(max(-1.,min(1.,sum(x*y for x,y in zip(ua,ub)))))
            rays=(ua,ub)
            widths=(pa['width'],pb['width'])
            props=(pa,pb)
            widening=[]
            for main in widening_routes:
                u,v=rays[main],rays[1-main]
                cross=u[0]*v[1]-u[1]*v[0]
                left=(cross>0)==((sa,sb)[main]>0)
                extra=config.get('widen_left' if left else 'widen_right',-1.)
                if extra<0:
                    extra=min(widths[main]*.35,widths[1-main]*.22/max(.5,abs(cross)))
                    extra*=max(0.,props[main].get('junction_widen_ratio',DEFAULT_WIDEN_RATIO))/100
                    extra*=global_widen.get('scale',100.)/100
                preferred=config.get('widen_taper',0.) or props[main].get('junction_widen_taper',0.) or global_widen.get('preferred',0.)
                widening.append((main,extra,preferred))
            rooms=_junction_approach_rooms(scene,junction,(a,b),(sa,sb)) if taxi_routes else available
            curved_base=None
            if taxi_routes and MIN_FORK_ANGLE<=angle<math.radians(165):
                if any(room>reach+.5 for room,reach in zip(rooms,available)):
                    paths=[g.subpath(route['points'],station,station+sign*room)
                           for route,station,sign,room in zip((a,b),junction['stations'],(sa,sb),rooms)]
                    if all(g.length(path)>.01 for path in paths) and (patch:=acute_fork_patch(paths,(wa,wb),candidate,widening,minimum)):
                        if patch.get('widened') or not any(extra>0 for _,extra,_ in widening):
                            patches.append(dict(patch,key=key))
                            continue
                        curved_base=patch
            if min(available)<.01:
                if curved_base:patches.append(dict(curved_base,key=key))
                continue
            for attempt in range(9):
                patch=corner_patch(junction['point'],ua,ub,wa,wb,candidate)
                if patch:
                    reach=[sum((point[k]-junction['point'][k])*ray[k] for k in (0,1)) for point,ray in ((patch['arc'][0],ua),(patch['arc'][-1],ub))]
                    if all(0<=reach[i]<=available[i]+1e-6 for i in (0,1)):
                        widened_corner=False
                        for main,extra,preferred in widening:
                            u,v=rays[main],rays[1-main]
                            left=u[0]*v[1]-u[1]*v[0]>0
                            if extra>0:
                                origin=junction['point']
                                normal=(-u[1],u[0]) if left else (u[1],-u[0])
                                other_normal=(v[1],-v[0]) if left else (-v[1],v[0])
                                half,other_half=((wa,wb)[i] for i in (main,1-main))
                                def offset_point(distance,offset):
                                    return [origin[k]+u[k]*distance+normal[k]*offset for k in (0,1)]
                                branch_edge=[origin[k]+other_normal[k]*other_half for k in (0,1)]
                                for fraction in (1.,.75,.5,.25,.125):
                                    added=extra*fraction
                                    if fraction!=1. and added<.25:break
                                    taper=min(min(rooms[main],available[main])-reach[main],max(minimum,preferred or 20*added))
                                    if taper<max(minimum,4*added):continue
                                    end=reach[main]+taper
                                    if end>available[main]+1e-6:continue
                                    toe=offset_point(end,half)
                                    slope=g.unit(offset_point(reach[main],half+added),toe)
                                    vertex=line_intersection(toe,slope,branch_edge,v)
                                    if vertex is None:continue
                                    edge_rays=(slope,v) if main==0 else (v,slope)
                                    widened=corner_patch(vertex,*edge_rays,0.,0.,candidate)
                                    if not widened:continue
                                    tips=(widened['arc'][0],widened['arc'][-1])
                                    ends=[sum((tip[k]-origin[k])*ray[k] for k in (0,1))
                                          for tip,ray in zip(tips,rays)]
                                    if not all(0<=d<=limit+1e-6 for d,limit in zip(ends,available)) or ends[main]>=end:
                                        continue
                                    widened['welds'].append([tips[main],toe,offset_point(end,half-.05),
                                                             offset_point(ends[main],half-.05)])
                                    patch,reach=widened,ends
                                    widened_corner=True
                                    patch.update(widened=True,taper_length=taper)
                                    break
                            if widened_corner:break
                        # Stitch each tangent edge to its actual centreline.
                        # The finite arms may curve away from the tangent line.
                        for i,(route,ray,sign,tip) in enumerate(((a,ua,sa,patch['arc'][0]),
                                                                 (b,ub,sb,patch['arc'][-1]))):
                            corner=patch['corner'];origin=junction['point']
                            # A tapered corner can move beyond the original overlap
                            # of the two corridors. Close both welds at the shared
                            # junction instead of leaving a pocket between them.
                            start=0. if widened_corner else max(
                                0.,sum((corner[k]-origin[k])*ray[k] for k in (0,1)))
                            finish=reach[i]
                            if finish<=start:continue
                            inner=[g.at(route['points'],junction['stations'][i]+sign*d)[0]
                                   for d in (finish,start)]
                            patch['welds'].append([corner,tip,*inner])
                        if curved_base and not widened_corner:
                            patches.append(dict(curved_base,key=key))
                        else:
                            patches.append(dict(patch,key=key,radius=candidate))
                        break
                candidate*=.5
            else:
                if curved_base:
                    patches.append(dict(curved_base,key=key))
                elif taxi_fork and MIN_FORK_ANGLE<=angle<ACUTE_FORK_ANGLE:
                    paths=[g.subpath(route['points'],station,station+sign*room)
                           for route,station,sign,room in zip((a,b),junction['stations'],(sa,sb),rooms)]
                    requested=max(.5,surface_radius-shoulder) if outer else surface_radius
                    if patch:=acute_fork_patch(paths,(wa,wb),requested,widening,minimum):
                        patches.append(dict(patch,key=key))
    return patches

def _fit_turn_arc(origin,routes,stations,sides,oa,ob,angle,tangent,local_radius):
    c=origin;p=[c[i]+oa[i]*tangent for i in (0,1)];q=[c[i]+ob[i]*tangent for i in (0,1)]
    bis=[oa[i]+ob[i] for i in (0,1)];size=math.hypot(*bis)
    cc=[c[i]+bis[i]/size*local_radius/math.sin(angle/2) for i in (0,1)]
    arc=circle_arc(cc,p,q)
    arc_length=g.length(arc)
    for index,(route,station,side) in enumerate(zip(routes,stations,sides)):
        endpoint=0 if index==0 else -1
        target=g.at(route['points'],station+side*tangent)[0]
        delta=[target[k]-arc[endpoint][k] for k in (0,1)]
        displacement=math.hypot(*delta)
        if displacement<1e-6:
            arc[endpoint]=target
            continue
        span=min(arc_length*.45,max(3*displacement,arc_length*.18))
        distance=0.
        indices=range(len(arc)) if index==0 else range(len(arc)-1,-1,-1)
        previous=None
        for i in indices:
            point=arc[i]
            if previous is not None:distance+=g.distance(previous,point)
            if distance>=span:break
            previous=point
            t=1-distance/span
            weight=t*t*(3-2*t)
            arc[i]=[point[k]+weight*delta[k] for k in (0,1)]
    # A curved arm can turn appreciably between the intersection and
    # the contact station. Match the live centreline tangent there.
    contacts=[]
    for route,station,side,travel in ((routes[0],stations[0],sides[0],-sides[0]),
                                      (routes[1],stations[1],sides[1],sides[1])):
        _,direction=g.at(route['points'],station+side*tangent)
        contacts.append([travel*value for value in direction])
    tangents=(g.unit(arc[0],arc[1]),g.unit(arc[-2],arc[-1]))
    from shapely.geometry import LineString
    if (not LineString(arc).is_simple or
        any(sum(x*y for x,y in zip(actual,wanted))<.995
            for actual,wanted in zip(tangents,contacts))):
        handle=min(g.distance(arc[0],arc[-1])*.45,arc_length/3)
        for scale in (1,.5,.25,.125):
            candidate=g.cubic(arc[0],arc[-1],*contacts,handle*scale,steps=48)
            if LineString(candidate).is_simple:
                arc=candidate
                break
        else:return None
    return arc


def _fork_turn_fitter(scene,junction,routes,sides,budgets):
    from geometry11 import LineString,polygon,unary_union
    from derived_cache import memo
    footprints=memo(scene,'junction_turn_footprints',dict)
    jid=junction['id']
    if jid not in footprints:
        corridors=memo(scene,'turn_corridor_polygons',dict)
        for route in routes:
            aid=route['id']
            if aid not in corridors:
                corridors[aid]=[polygon(poly) for poly in corridor_parts(route['points'],route['props']['width'])]
        shapes=[shape for route in routes for shape in corridors[route['id']]]
        for patch in fillets(scene,junction):
            shapes.extend(polygon(poly) for poly in (patch['polygon'],*patch['welds']))
        footprint=unary_union(shapes).buffer(.001)
        # Prepared once: the radius search tests containment many times.
        from shapely import prepare
        prepare(footprint)
        footprints[jid]=(shapes,footprint)
    shapes,footprint=footprints[jid]
    extensions=[]
    arms=[]
    for route,station,side in zip(routes,junction['stations'],sides):
        length=g.length(route['points'])
        room=min(station if side<0 else length-station,budgets.get(route['id'],length))
        path=g.subpath(route['points'],station,station+side*room)
        if route['id'] not in budgets and room<route['props']['width'] and room>.01:
            heading=g.unit(path[-2],path[-1])
            continuations=[]
            for other in route_objects(scene).values():
                if other['id'] in junction['assets'] or other['kind']!=route['kind'] or other['name']!=route['name']:
                    continue
                for points in (other['points'],list(reversed(other['points']))):
                    if g.distance(path[-1],points[0])>.05:continue
                    alignment=sum(x*y for x,y in zip(heading,g.unit(points[0],points[1])))
                    if alignment>.9:continuations.append((alignment,points,other))
            if continuations:
                _,points,other=max(continuations,key=lambda item:item[0])
                path.extend(points[1:])
                extensions.extend(polygon(poly) for poly in corridor_parts(other['points'],other['props']['width']))
        arms.append([(p,q,g.unit(p,q)) for p,q in zip(path,path[1:]) if g.distance(p,q)>1e-6])
    if extensions:
        footprint=unary_union(shapes+extensions).buffer(.001)
        from shapely import prepare
        prepare(footprint)
    if not all(arms):return footprint,lambda radius:None
    u,v=arms[0][0][2],arms[1][0][2]
    facing=1 if u[0]*v[1]-u[1]*v[0]>0 else -1

    def fit(radius):
        # Intersect the two loci of circle centres. Using each live segment
        # lets a tangent point pass a bend in either centreline.
        candidates=[]
        for arm,sign in zip(arms,(facing,-facing)):
            centres=[]
            for p,q,(ux,uy) in arm:
                delta=(-sign*uy*radius,sign*ux*radius)
                centres.append(([p[i]+delta[i] for i in (0,1)],
                                [q[i]+delta[i] for i in (0,1)],delta))
            candidates.append(centres)
        for p,q,first in candidates[0]:
            for s,t,second in candidates[1]:
                center=g.crossing(p,q,s,t)
                if center is None:continue
                a,b=([center[i]-delta[i] for i in (0,1)] for delta in (first,second))
                if g.distance(a,b)<.01:continue
                arc=circle_arc(center,a,b,steps=60)
                if (sum(x*y for x,y in zip(g.unit(p,q),g.unit(arc[0],arc[1])))<-.99
                        and sum(x*y for x,y in zip(g.unit(s,t),g.unit(arc[-2],arc[-1])))>.99
                        and footprint.covers(LineString(arc))):
                    return arc
        return None
    return footprint,fit


def _fork_turn_limit(fit,base_radius,width):
    low,high=base_radius,base_radius+width
    for _ in range(5):
        if fit(high) is None:break
        low,high=high,high*2
    for _ in range(12):
        trial=(low+high)/2
        if fit(trial):low=trial
        else:high=trial
    return low


def turn_guides(scene,junction,visible_only=True,endpoint_budgets=None,*,edit_key=None,edit_radius=None):
    """Turn guides of one junction (runtime memo per scene state; callers get copies)."""
    from derived_cache import memo
    cache=memo(scene,'turn_guide_rows',dict)
    key=(junction['id'],tuple(junction['assets']),tuple(junction['stations']),tuple(junction['point']),
         visible_only,None if endpoint_budgets is None else tuple(sorted(endpoint_budgets.items())),
         edit_key,edit_radius)
    rows=cache.get(key)
    if rows is None:
        rows=cache[key]=_turn_guides(scene,junction,visible_only,endpoint_budgets,
                                     edit_key=edit_key,edit_radius=edit_radius)
    return [dict(row,points=[list(p) for p in row['points']]) for row in rows]


def _turn_guides(scene,junction,visible_only=True,endpoint_budgets=None,*,edit_key=None,edit_radius=None):
    routes=route_objects(scene)
    a,b=[routes[aid] for aid in junction['assets']]
    def rapid_exit(route):
        props=route['props']
        return (props.get('rapid_exit') or props.get('rapid_drawn_axis56')
                or scene.movements.get(route['id'],{}).get('role')=='RAPID_EXIT')
    if rapid_exit(a) and rapid_exit(b):
        return []
    side,rapid=rapid_junction(scene,a,b)
    if side=='runway':return []
    if side=='taxi' and rapid['props'].get('rapid_geometry39',{}).get('drawn_axis39'):
        # The authored fillet and its reverse branch already describe this join.
        return []
    if endpoint_budgets is None and any(scene.assets.get(aid,{}).get('props',{}).get('terminal_backup13') for aid in junction['assets']):
        candidate=rounded_terminal_joins(scene,crossings(scene))[1].get(junction['id'])
        if candidate:
            arc,assets,_,_=candidate
            key=':'.join('1' if s<g.length(a['points'])/2 else '-1' for s,a in zip(junction['stations'],assets))
            if visible_only and not scene.data.get('junctions',{}).get(junction['id'],{}).get('guides',{}).get(key,True):return []
            return [dict(key=key,points=arc,label=' / '.join(a['name'] for a in assets))]

    # An explicit connector already describes this movement. Synthesizing an
    # additional turn at its own parent anchor creates the spurious return loop.
    for oid in junction['assets']:
        m=scene.movements.get(oid)
        if m and any(other in (m['from']['asset'],m['to']['asset']) for other in junction['assets'] if other!=oid):return []
    result=[]
    config=scene.data.get('junctions',{}).get(junction['id'],{})
    side,rapid=rapid_junction(scene,a,b)
    radius=config.get('radius',min(a['props'].get('turn_radius',25),b['props'].get('turn_radius',25)))
    if side=='taxi':radius=rapid['props'].get('reverse_join_radius') or radius
    visible=config.get('guides',{})
    for side_a in (-1,1):
        for side_b in (-1,1):
            key=f'{side_a}:{side_b}'
            if edit_key is not None and key!=edit_key:continue
            if visible_only and not visible.get(key,True):continue
            from pavement10 import runway_terminal
            if any(route['kind']=='RUNWAY' and (end:=runway_terminal(route,station))
                   and side!=end[2] for route,station,side in zip(
                       (a,b),junction['stations'],(side_a,side_b))):continue
            oa,reach_a=junction_arm(a['points'],junction['stations'][0],side_a)
            ob,reach_b=junction_arm(b['points'],junction['stations'][1],side_b)
            angle=math.acos(max(-.99999,min(.99999,sum(x*y for x,y in zip(oa,ob)))))
            if angle>=math.radians(178):continue
            if angle<MIN_FORK_ANGLE:continue
            acute=angle<ACUTE_FORK_ANGLE and is_taxi_fork((a,b),junction['stations'])
            if angle<=math.radians(15) and not acute:continue
            available=[reach_a,reach_b]
            if min(available)<.01:continue
            if endpoint_budgets:
                available=[min(room,endpoint_budgets.get(route['id'],room)) for room,route in zip(available,(a,b))]
            sides=(side_a,side_b)
            budgets=dict(endpoint_budgets or {})
            taxi_routes=all(route['kind'] in ('TAXIWAY','APRON_TAXIWAY','STAND_TAXILANE') for route in (a,b))
            if taxi_routes and not acute:
                for route,station,direction in zip((a,b),junction['stations'],sides):
                    length=g.length(route['points'])
                    room=station if direction<0 else length-station
                    budgets[route['id']]=min(room,budgets.get(route['id'],room))
                bends=any(budgets[route['id']]-room>.5 for route,room in zip((a,b),available))
            else:
                bends=False
            live_fit=acute or bends
            if bends:
                # Keep the tangent search local to this junction. A sharp
                # vertex is traversable, while the next junction is a limit.
                for route,room in zip((a,b),_junction_approach_rooms(scene,junction,(a,b),sides)):
                    budgets[route['id']]=min(budgets[route['id']],room)
            local_radius=edit_radius if edit_radius is not None else config.get('guide_radii',{}).get(key,radius)
            tangent=local_radius/math.tan(angle/2)
            if min(available)<tangent:
                tangent=min(available)*.98
                local_radius=tangent*math.tan(angle/2)
            footprint=None
            max_radius=min(available)*.98*math.tan(angle/2)
            expanded=None
            if live_fit:
                from derived_cache import memo
                from geometry11 import LineString
                cache=memo(scene,'fork_turn_limits',dict)
                cache_key=(junction['id'],side_a,side_b,tuple(sorted(budgets.items())))
                if cache_key not in cache:
                    footprint,fit=_fork_turn_fitter(scene,junction,(a,b),sides,budgets)
                    limit=_fork_turn_limit(fit,max_radius,min(a['props']['width'],b['props']['width']))
                    cache[cache_key]=(footprint,fit,limit)
                footprint,fit,max_radius=cache[cache_key]
                wanted=edit_radius if edit_radius is not None else config.get('guide_radii',{}).get(key,radius)
                if wanted>local_radius:
                    expanded_radius=min(wanted,max_radius)
                    if expanded_radius>local_radius and (expanded:=fit(expanded_radius)):
                        local_radius=expanded_radius
                    elif edit_radius is not None and wanted>max_radius+1e-6:
                        continue
            requested_radius=local_radius
            if expanded:
                arc=expanded
            else:
                scales=(1.,.8,.6,.4,.25,.125) if live_fit and edit_radius is None else (1.,)
                for scale in scales:
                    local_radius=requested_radius*scale
                    if scale<1. and local_radius<.5:continue
                    tangent=local_radius/math.tan(angle/2)
                    arc=_fit_turn_arc(junction['point'],(a,b),junction['stations'],
                                      (side_a,side_b),oa,ob,angle,tangent,local_radius)
                    if arc and (footprint is None or footprint.covers(LineString(arc))):break
                else:
                    continue
            result.append(dict(key=key,points=arc,label=f'{a["name"]} {"起点侧" if side_a<0 else "终点侧"} ↔ {b["name"]} {"起点侧" if side_b<0 else "终点侧"}'))
            result[-1].update(radius=local_radius,max_radius=max_radius)
    return result



def rounded_terminal_joins(scene,junctions):
    # Every terminal-backup junction asks for the whole table; build it once per
    # scene state (runtime memo only, keyed by the junction list identity).
    from derived_cache import memo
    return memo(scene,'rounded_terminal_joins',lambda:_rounded_terminal_joins(scene,junctions),junctions)

def _rounded_terminal_joins(scene,junctions):
    routes=route_objects(scene)
    trims={}
    bands={}
    candidates=[]
    endpoint_usage={}
    for junction in junctions:
        ids=junction['assets']
        assets=[routes[aid] for aid in ids]
        if any(a['kind']=='RUNWAY' or a['id'] not in scene.assets for a in assets):continue
        if not any(a['props'].get('terminal_backup13') for a in assets):continue
        lengths=[g.length(a['points']) for a in assets]
        stations=junction['stations']
        if any(min(s,L-s)>.1 for s,L in zip(stations,lengths)):continue
        directions=[1 if s<L/2 else -1 for s,L in zip(stations,lengths)]
        candidates.append((junction,ids,assets,lengths,directions))
        for aid,direction in zip(ids,directions):endpoint_usage.setdefault(aid,set()).add(direction)
    for junction,ids,assets,lengths,directions in candidates:
        budgets={aid:L*.495 for aid,L in zip(ids,lengths) if len(endpoint_usage[aid])==2}
        guides=turn_guides(scene,junction,visible_only=False,endpoint_budgets=budgets)
        if len(guides)!=1:continue
        arc=guides[0]['points']
        ends=[g.project(a['points'],point)[1] for a,point in zip(assets,(arc[0],arc[-1]))]
        if any(aid in trims and (direction==1 and trims[aid][0]>0 or direction<0 and trims[aid][1]<L)
               for aid,L,direction in zip(ids,lengths,directions)):continue
        for aid,L,station,direction in zip(ids,lengths,ends,directions):
            lo,hi=trims.get(aid,(0,L))
            trims[aid]=(station,hi) if direction==1 else (lo,station)
        _,tangent_a=g.at(assets[0]['points'],ends[0])
        _,tangent_b=g.at(assets[1]['points'],ends[1])
        entry=[-directions[0]*n for n in tangent_a]
        exit=[directions[1]*n for n in tangent_b]
        bands[junction['id']]=(arc,assets,entry,exit)
    return trims,bands


def terminal_band(arc,assets,entry,exit,outer):
    widths=[a['props']['width']/2+(shoulder_width(a['kind'],a['props']) if outer else 0) for a in assets]
    if outer and all(not shoulder_width(a['kind'],a['props']) for a in assets):return []
    left,right=[],[]
    for i,p in enumerate(arc):
        t=i/(len(arc)-1)
        width=(1-t)*widths[0]+t*widths[1]
        u=entry if i==0 else exit if i==len(arc)-1 else g.unit(arc[i-1],arc[i+1])
        # Join both adjoining corridors through a small tangent overlap.
        shift=-.004 if i==0 else .004 if i==len(arc)-1 else 0.
        x,y=p[0]+shift*u[0],p[1]+shift*u[1]
        left.append([x-u[1]*width,y+u[0]*width])
        right.append([x+u[1]*width,y-u[0]*width])
    return left+list(reversed(right))
