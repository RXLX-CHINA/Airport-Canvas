"""Direct editing of individual generated junction turn guides."""
from shapely import LineString

import scene_geometry as g
from pavement_geometry import turn_guides


def editable_guides(scene, junction):
    return [row for row in turn_guides(scene,junction,visible_only=False) if 'radius' in row]


def pavement_at(scene, junction, guide, frame=None):
    from geometry11 import polygon, unary_union
    from scene_render import surface_geometry
    x,y=junction['point']
    # The search extends to the largest supported radius; distant surfaces
    # cannot affect the containment test.
    reach=max(g.distance((x,y),p) for p in guide['points'])
    limit=reach*max(1.,guide['max_radius']/guide['radius'])+1
    shapes=[]
    rows=(row for row in frame if row.get('pavement_base') and row['type']=='polygon') if frame is not None else surface_geometry(scene)['pavement']
    for row in rows:
        xs,ys=zip(*row['points'])
        if min(xs)<=x+limit and max(xs)>=x-limit and min(ys)<=y+limit and max(ys)>=y-limit:
            shapes.append(polygon(row['points']))
    return unary_union(shapes).buffer(.001)


def limited_guide(scene, junction, current, requested, pavement):
    def fitted(radius):
        rows=turn_guides(scene,junction,visible_only=False,edit_key=current['key'],edit_radius=radius)
        return rows[0] if rows and pavement.covers(LineString(rows[0]['points'])) else None

    requested=max(min(.5,current['max_radius']),min(requested,current['max_radius']))
    if result:=fitted(requested):
        return result
    safe=fitted(current['radius'])
    if safe is None:
        return None
    limit=requested
    for _ in range(12):
        trial=(safe['radius']+limit)/2
        if result:=fitted(trial):
            safe=result
        else:
            limit=trial
    return safe
