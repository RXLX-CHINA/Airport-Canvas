"""Static aircraft dimensions in metres for stand preset geometry."""

# ICAO Doc 9184, Part 1, Tables II-1-1 and II-1-2, hosted by the Swiss FOCA.
SOURCE = 'https://www.bazl.admin.ch/dam/en/sd-web/54hjzEF8T3Js/9184_p1_cons_en.pdf#page=84'
AIRCRAFT = (
    ('A318', 34.10, 31.45), ('A319neo', 35.80, 33.84),
    ('A320neo', 35.80, 37.57), ('A321neo', 35.80, 44.51),
    ('A300', 44.83, 54.08), ('A330-300', 60.30, 63.67),
    ('A350-900', 64.75, 66.61), ('A350-1000', 64.75, 73.59),
    ('A380', 79.75, 72.73), ('737 MAX 7', 35.92, 33.63),
    ('737 MAX 8', 35.92, 39.47), ('737 MAX 9', 35.92, 42.11),
    ('747-400', 64.92, 69.85), ('747-8', 68.40, 76.25),
    ('757-200', 38.06, 47.32), ('767-200ER', 47.57, 48.51),
    ('767-300ER', 47.57, 54.94), ('777-200ER', 60.93, 63.73),
    ('777-300ER', 64.80, 73.86), ('787-8', 60.12, 56.72),
    ('787-9', 60.12, 62.81),
    ('Q200', 25.89, 20.78), ('Q400', 28.42, 32.83),
    ('E175', 28.65, 31.68), ('E190', 28.72, 36.24),
    ('A220-100', 35.10, 34.10), ('A220-300', 35.10, 38.70),
    ('ATR 42-600', 24.57, 22.67), ('ATR 72-600', 27.05, 27.17),
    ('Saab 340', 21.44, 19.73), ('Cessna 172', 10.90, 8.20),
    ('Cessna 150', 9.96, 7.01), ('Beech B200', 16.61, 13.34),
)
STOP_MERGE_DISTANCE = 1.
STOP_LABEL_LINE_GAP = .035

# Display preference for typical commercial stands, independent of fit.
_LABEL_PRIORITY = {model.casefold(): rank for rank, model in enumerate((
    'A320neo','737 MAX 8','A321neo','A319neo','787-9','777-300ER',
    'A330-300','A350-900','787-8','A350-1000','737 MAX 9','737 MAX 7',
    'A220-300','E190','ATR 72-600','Q400','A220-100','E175','777-200ER',
    '747-400','747-8','767-300ER','757-200','A380','Cessna 172',
))}


def stop_label_lines(codes):
    ordered=sorted(codes,key=lambda code:_LABEL_PRIORITY.get(code.strip().casefold(),len(_LABEL_PRIORITY)))[:8]
    return [' / '.join(ordered[i:i+4]) for i in range(0,len(ordered),4)]


def fitting_stop_offsets(scene, stand, boundary):
    from geometry11 import polygon
    from stand11 import frame
    from stand_profiles import safety_profile

    props=stand['props']
    _,forward,left=frame(stand)
    ox,oy=stand['points'][-1]
    def local(points):
        return [[(x-ox)*u+(y-oy)*v for u,v in (forward,left)] for x,y in points]

    limit_local=polygon(local(boundary)).buffer(.001)
    if limit_local.is_empty:return {}
    low,_,high,_=limit_local.bounds
    fits={}
    for model,span,length in AIRCRAFT:
        if span>props['aircraft_span'] or length>props['aircraft_length']:
            continue
        candidate=dict(stand,props=dict(props,width=span,aircraft_span=span,aircraft_length=length,stops=[]))
        points=local(safety_profile(scene,candidate))
        start=low-min(x for x,_ in points)
        end=high-max(x for x,_ in points)
        if start>end:continue
        # Try the design stop first, then find a position on the stand axis.
        shifts=[max(start,min(end,0.))]
        shifts.extend(start+(end-start)*i/48 for i in range(49))
        for shift in shifts:
            shifted=[[x+shift,y] for x,y in points]
            if limit_local.covers(polygon(shifted)):
                fits[model]=(shift,points)
                break
    groups=[]
    for model,(preferred,points) in sorted(fits.items(),key=lambda item:item[1][0],reverse=True):
        for i,(first,shared,members) in enumerate(groups):
            if first-preferred>=STOP_MERGE_DISTANCE:continue
            combined=[*members,model]
            chosen=next((offset for offset in (shared,preferred,(shared+preferred)/2)
                         if all(limit_local.covers(polygon([[x+offset,y] for x,y in fits[name][1]]))
                                for name in combined)),None)
            if chosen is not None:
                groups[i]=(first,chosen,combined)
                break
        else:
            groups.append((preferred,preferred,[model]))
    return {model:offset for _,offset,members in groups for model in members}


def aircraft_stop_rows(offsets, existing):
    """Replace catalog-generated rows while keeping manually placed stops."""
    rows=[row for row in existing if not row.get('id','').startswith('catalog-')]
    manual={model.strip().casefold() for row in rows
            for model in (row.get('aircraft_types') or row.get('aircraft','').split(','))}
    groups={}
    for model,offset in offsets.items():
        if model.casefold() not in manual:
            groups.setdefault(offset,[]).append(model)
    for offset,models in sorted(groups.items(),reverse=True):
        rows.append(dict(id='catalog-'+models[0],name=str(len(rows)+1),aircraft=', '.join(models),
                         aircraft_types=models,offset=offset,lateral=0.,rotation=0.,
                         shape='T',length=2.,width=.15,visible=True))
    return rows
