"""Lightweight pavement tracing using the ordinary editable scene axes."""
import math

import scene_geometry as g


COLORS = dict(RUNWAY='#ec6555', TAXIWAY='#00a6ca', APRON_TAXIWAY='#10a88b',
              STAND_TAXILANE='#af80db', APRON='#10a88b', ROAD='#dc8c30',
              STAND='#af80db', EQUIPMENT='#8093a4')


def lines(scene, visible):
    items=[]
    for oid,asset in scene.assets.items():
        kind=asset['kind']
        color=COLORS.get(kind)
        if not color or not visible(oid):
            continue
        points=asset['points']
        if kind in ('APRON','EQUIPMENT'):
            points=[*points,points[0]]
        items.append(dict(type='line',oid=oid,points=points,stroke=color,
                          cosmetic_pen=True,screen_weight=1.8))
    for oid,movement in scene.movements.items():
        if movement.get('legacy_attachment') or not visible(oid):
            continue
        points=[g.at(scene.assets[port['asset']]['points'],port['station'])[0]
                for port in (movement['from'],movement['to'])]
        if points[0]!=points[1]:
            items.append(dict(type='line',oid=oid,points=points,stroke=COLORS['TAXIWAY'],
                              cosmetic_pen=True,screen_weight=1.8))
    return items


def classify(scene, new_ids):
    """Classify untyped traces using explicit attachments and apron containment."""
    from geometry11 import LineString, polygon
    from project10 import rapid_option

    routes=[asset for oid,asset in scene.assets.items() if oid in new_ids
            and asset['kind']=='TAXIWAY' and not asset['props'].get('rapid_exit')]
    if not routes:
        return
    aprons=[polygon(a['points']) for a in scene.assets.values() if a['kind']=='APRON'
            and not a['props'].get('turn_pad')]
    stand_axes={a['props'].get('entry_asset') for a in scene.assets.values() if a['kind']=='STAND'}
    with scene.transaction('F9: classify taxiway traces'):
        for asset in routes:
            oid=asset['id']
            points=asset['points']
            mouths=[]
            for movement in scene.movements.values():
                for side,other in (('from','to'),('to','from')):
                    port,remote=movement[side],movement[other]
                    runway=scene.assets[remote['asset']]
                    if port['asset']==oid and runway['kind']=='RUNWAY':
                        mouths.append((port,remote,runway))
            if len(mouths)==1:
                port,remote,runway=mouths[0]
                length=g.length(points)
                station=port['station']
                if min(station,length-station)<=1 and length>1:
                    _,axis=g.at(points,station)
                    _,runway_axis=g.at(runway['points'],remote['station'])
                    cosine=min(1.,abs(sum(a*b for a,b in zip(axis,runway_axis))))
                    if 20<=math.degrees(math.acos(cosine))<=55:
                        rapid_option(scene,oid,True)
                        continue
            if oid in stand_axes:
                asset['kind']='STAND_TAXILANE'
            elif (not asset['props'].get('keep_taxiway_type',False) and aprons
                  and any(apron.covers(LineString(points)) for apron in aprons)):
                asset['kind']='APRON_TAXIWAY'
