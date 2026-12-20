"""One drag snap decision shared by grouped-stand preview and commit."""
import scene_geometry as g
import terminal19 as terminal
from transform11 import members

def stands(scene,roots):
    return sorted(aid for aid in members(scene,roots) if aid in scene.assets and scene.assets[aid]['kind']=='STAND')

def candidate(scene,roots,delta,tolerance):
    rows=[]
    for aid in stands(scene,roots):
        a=scene.assets[aid]
        if not a['props'].get('bridge_snap19',True):continue
        home=terminal.stand_home(scene,a);q=[home[k]+delta[k] for k in (0,1)]
        for b in terminal.buildings(scene):
            if b['props']['building_role19']!='BRIDGE':continue
            tip=terminal.bridge_tip(b);distance=g.distance(q,tip)
            if distance<=tolerance:rows.append((distance,aid,b['id'],[tip[k]-home[k] for k in (0,1)],tip))
    return min(rows,key=lambda row:(row[0],row[1],row[2])) if rows else None

_UNIONS=None

def road_on_apron(scene,patches=None):
    from geometry11 import polygon,polygons,unary_union,LineString
    from roads10 import raw_surface_extras
    global _UNIONS
    apron_key=tuple(tuple(map(tuple,a['points'])) for a in scene.assets.values() if a['kind']=='APRON' and not a['props'].get('turn_pad'))
    runway_key=tuple((tuple(map(tuple,a['points'])),a['props']['width']) for a in scene.assets.values() if a['kind']=='RUNWAY')
    if _UNIONS is None or _UNIONS[0]!=(apron_key,runway_key):
        # Unions of unchanged aprons/runways are reused between rebuilds.
        unions=(unary_union([polygon(list(map(list,points))) for points in apron_key]),
                unary_union([LineString(list(map(list,points))).buffer(width/2,cap_style=2) for points,width in runway_key]))
        _UNIONS=((apron_key,runway_key),unions)
    aprons,runway=_UNIONS[1]
    if aprons.is_empty:return []
    items=[]
    for a in scene.assets.values():
        if a['kind']=='ROAD':items.append(dict(type='polygon',oid=a['id'],points=__import__('pavement_geometry').corridor(a['points'],a['props']['width']),fill=a['props'].get('pavement_color','#737b83'),stroke=None))
    items.extend(raw_surface_extras(scene) if patches is None else patches);out=[]
    for item in items:
        piece=polygon(item['points'])
        if not aprons.intersects(piece):continue  # empty intersection: nothing on an apron
        shape=piece.intersection(aprons).difference(runway)
        for part in polygons(shape):out.append(dict(item,points=[list(q) for q in part.exterior.coords][:-1],road_priority20_5=True,surface10=True))
    return out
