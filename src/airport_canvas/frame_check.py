"""Check that incremental frames equal full rebuilds. Opens no window and uses no network.

    python frame_check.py                    every sample in docs/ac-projects
    python frame_check.py ZSQD VMMC          selected samples
    python frame_check.py --passes           also recompute every reused pass and compare it
    python frame_check.py --reference DIR    also compare full frames with another source tree,
                                             e.g. an export of main: git archive main | tar -x -C DIR
    python frame_check.py --editor ZSQD      drive the real editor offscreen, including the
                                             idle-time check and a deliberately corrupted cache

Each sample is edited step by step (moves, property changes, renames, deletions,
undo and redo, settings and group changes). After every step the frame built
with reuse must equal a full rebuild exactly, floats included. A source tree
without frame_memo has no reuse to check; there only --reference compares anything.
"""
import argparse,copy,hashlib,json,os,pickle,random,subprocess,sys,tempfile,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE=Path(__file__).resolve().parent
SAMPLES=HERE.parents[1]/'docs'/'ac-projects'
OPTIONS=(False,True,True)


def arguments():
    parser=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('samples',nargs='*',help='sample names without .ACP (default: all)')
    parser.add_argument('--per-kind',type=int,default=2,help='objects edited per kind')
    parser.add_argument('--props',type=int,default=1,help='objects per kind whose every property is changed')
    parser.add_argument('--passes',action='store_true',help='recompute each reused pass and compare')
    parser.add_argument('--reference',help='source directory of the version to compare full frames with')
    parser.add_argument('--editor',action='store_true',help='run the editor-level check instead')
    parser.add_argument('--jobs',type=int,default=max(1,min(4,(os.cpu_count() or 2)//2)))
    parser.add_argument('--verbose',action='store_true',help='print every step')
    parser.add_argument('--source',help=argparse.SUPPRESS)
    parser.add_argument('--digests',help=argparse.SUPPRESS)
    parser.add_argument('--child',action='store_true',help=argparse.SUPPRESS)
    return parser.parse_args()


def steps(scene,per_kind,props):
    """A fixed sequence of edits; identical for every source tree given the same sample."""
    rng=random.Random(7);kinds={}
    for aid,asset in scene.assets.items():kinds.setdefault(asset['kind'],[]).append(aid)
    def rename(aid):
        with scene.transaction('rename'):scene.assets[aid]['name']+='X'
    for kind,ids in kinds.items():
        picked=ids if len(ids)<=per_kind else rng.sample(ids,per_kind)
        for aid in picked:
            yield f'move {kind} {aid}',lambda aid=aid:scene.update_asset(aid,points=[[x+.75,y-.4] for x,y in scene.assets[aid]['points']])
        for aid in picked[:props]:
            for key,value in list(scene.assets[aid]['props'].items()):
                if key=='parent_id':continue
                if isinstance(value,bool):yield f'flip {kind} {aid} {key}',lambda aid=aid,key=key,value=value:scene.update_asset(aid,props={key:not value})
                elif isinstance(value,(int,float)) and value:yield f'scale {kind} {aid} {key}',lambda aid=aid,key=key,value=value:scene.update_asset(aid,props={key:value*1.1})
        if picked:yield f'rename {kind} {picked[0]}',lambda aid=picked[0]:rename(aid)
    for mid in list(scene.movements)[:per_kind]:
        def shift(mid=mid):
            with scene.transaction('movement'):
                for end in ('from','to'):
                    port=scene.movements[mid][end]
                    if isinstance(port.get('station'),(int,float)):port['station']+=1.5
        yield f'movement {mid}',shift
    def setting(key,value):
        def run():
            with scene.transaction('meta'):scene.data['meta'][key]=value
        return run
    first=list(scene.assets)[:3]
    yield 'hide and fade objects',setting('object_display',{first[0]:{'hidden':True},first[1]:{'opacity':.5}})
    yield 'layer order',setting('draw_order',{'object':list(reversed(list(scene.assets)[:40]))})
    yield 'guidance outline',setting('guidance_black_outline',not scene.data['meta'].get('guidance_black_outline',False))
    yield 'chart document',setting('chart_f8',dict(scene.data['meta'].get('chart_f8') or {},frame_check=1))
    yield 'lighting document',setting('lighting_f7',dict(scene.data['meta'].get('lighting_f7') or {},frame_check=1))
    def group():
        with scene.transaction('group'):
            for item in list(scene.data['groups'].values())[:1]:item['name']+='x'
    yield 'rename group',group
    def override():
        with scene.transaction('override'):
            for oid in list(scene.data['generated_overrides'])[:1]:scene.data['generated_overrides'].pop(oid)
    yield 'drop generated override',override
    for kind in ('STAND','EQUIPMENT','MARKING','ROAD'):
        if kinds.get(kind):yield f'delete {kind}',lambda kind=kind:scene.delete(next(k for k,a in scene.assets.items() if a['kind']==kind))
    for index in range(6):yield f'undo {index}',scene.undo
    for index in range(3):yield f'redo {index}',scene.redo


def difference(a,b):
    if len(a[0])!=len(b[0]):return f'{len(a[0])} items instead of {len(b[0])}'
    for index,(x,y) in enumerate(zip(a[0],b[0])):
        if x!=y:return f'item {index} oid={y.get("oid")} fields={sorted(k for k in set(x)|set(y) if x.get(k)!=y.get(k))}'
    if a[1]!=b[1]:return 'automatic marks '+str([k for k in set(a[1])|set(b[1]) if a[1].get(k)!=b[1].get(k)][:4])
    return 'junctions'


def check_sample(name,args):
    """Edit one sample; returns the number of mismatching frames."""
    from qt_core21 import application
    application()
    from airport_scene import AirportScene
    import live_gui
    try:from frame_memo import FrameMemo
    except ImportError:FrameMemo=None
    scene=AirportScene.load(SAMPLES/(name+'.ACP'))
    memo=FrameMemo() if FrameMemo and not args.digests else None
    if memo is not None:memo.verify=args.passes
    digests=[];failures=0;frames=0;spent=[0.,0.]
    def compare(label):
        nonlocal failures,frames
        start=time.perf_counter();full=live_gui.build_frame(copy.deepcopy(scene.data),OPTIONS,False)[:3];spent[0]+=time.perf_counter()-start
        text=json.dumps(full,ensure_ascii=False,default=repr,separators=(',',':'))
        digests.append([label,hashlib.blake2b(text.encode('utf-8','surrogatepass'),digest_size=12).hexdigest()])
        if memo is None:return
        start=time.perf_counter();reused=live_gui.build_frame(copy.deepcopy(scene.data),OPTIONS,False,memo)[:3];spent[1]+=time.perf_counter()-start
        frames+=1;same=reused==full;wrong=list(memo.mismatches);memo.mismatches.clear()
        if not same or wrong:failures+=1
        if not same or wrong or args.verbose:
            counts=' '.join(f'{k}:{hit}/{hit+miss}' for k,(hit,miss) in memo.stats.items())
            print(f'{"ok  " if same and not wrong else "FAIL"} {name} {label:<46s} [{counts}]'
                  +('' if same else '  frame differs: '+difference(reused,full))
                  +(f'  pass differs: {wrong}' if wrong else ''),flush=True)
    compare('open');compare('open again')
    for label,edit in steps(scene,args.per_kind,args.props):
        try:edit()
        except Exception as exc:
            if args.verbose:print(f'skip {name} {label}: {type(exc).__name__} {str(exc)[:50]}',flush=True)
            continue
        compare(label)
    if args.digests:Path(args.digests).write_text(json.dumps(digests),encoding='utf-8')
    else:print(f'{name}: {frames} frames, {failures} mismatches, full {spent[0]:.0f} s, reused {spent[1]:.0f} s',flush=True)
    return failures,digests


def check_editor(name):
    """The editor must skip view-only edits, reuse the rest, and catch a corrupted cache."""
    from qt_core21 import application
    qt=application()
    import qt_app21,live_gui,user_settings34,frame_memo
    from airport_scene import AirportScene
    folder=Path(tempfile.mkdtemp(prefix='frame-check-'))
    user_settings34.path=lambda:folder/'preferences.aci'
    qt_app21.AirportApp.recovery_directory=staticmethod(lambda:folder/'Recovery')
    qt_app21.AirportApp.publish_recovery=lambda self,scene:None
    app=qt_app21.AirportApp(AirportScene())
    app.frame_check_log=lambda:folder/'frame_check.log'
    app.incremental_frames=True;app.verify_frames=True
    app.q.resize(1400,900);app.q.show()
    def settle(limit=600):
        start=time.perf_counter()
        while time.perf_counter()-start<limit:
            qt.processEvents()
            busy=(app._future is not None or app._render_after or app._poll_after or app._pending_frame
                  or app._frame_key!=app.current_frame_key()
                  or any(app.__dict__.get(key) for key in ('_check_after','_check_future','_check_poll')))
            if not busy:return
            time.sleep(.005)
        raise TimeoutError('editor did not settle')
    app.open(SAMPLES/(name+'.ACP'));settle()
    scene=app.scene;builds=[0];build=live_gui.build_frame
    def counted(*a,**k):
        if len(a)>3 and a[3] is not None:builds[0]+=1
        return build(*a,**k)
    live_gui.build_frame=counted
    failures=0
    def step(label,edit,rebuilds,expect_failure=False):
        nonlocal failures
        before=builds[0];caught=app.__dict__.get('frame_check_failures',0)
        edit();app.refresh();settle()
        full=tuple(build(copy.deepcopy(scene.data),app.options(),False)[:2])
        good=((app.render_items,app.auto_assets)==full and (builds[0]>before)==rebuilds
              and (app.__dict__.get('frame_check_failures',0)>caught)==expect_failure)
        if not good:failures+=1
        print(f'{"ok  " if good else "FAIL"} {name} {label:<38s} rebuilt={builds[0]-before} matches_full={(app.render_items,app.auto_assets)==full} '
              f'checks={app.__dict__.get("frame_checks",0)} caught={app.__dict__.get("frame_check_failures",0)}',flush=True)
    def setting(key,value):
        def run():
            with scene.transaction('meta'):scene.data['meta'][key]=value
        return run
    def move(kind):
        aid=next((k for k,a in scene.assets.items() if a['kind']==kind),None)
        return lambda:aid and scene.update_asset(aid,points=[[x+.6,y+.2] for x,y in scene.assets[aid]['points']])
    stand=next(k for k,a in scene.assets.items() if a['kind']=='STAND')
    step('move stand',move('STAND'),True)
    step('chart document',setting('chart_f8',dict(scene.data['meta'].get('chart_f8') or {},frame_check=1)),False)
    step('lighting document',setting('lighting_f7',dict(scene.data['meta'].get('lighting_f7') or {},frame_check=1)),False)
    step('project name',setting('name','frame check'),False)
    step('move equipment',move('EQUIPMENT'),True)
    step('move marking',move('MARKING'),True)
    step('hide object',setting('object_display',{stand:{'hidden':True}}),True)
    step('undo',scene.undo,True)
    # A cache that returns a wrong result must be noticed, replaced and switched off.
    recall=frame_memo.FrameMemo.recall
    def corrupted(self,scene,name,compute,*rest):
        value=recall(self,scene,name,compute,*rest)
        return value[:-1] if name=='taxi_edges' and len(value)>1 else value
    frame_memo.FrameMemo.recall=corrupted
    step('move stand with corrupted cache',move('STAND'),True,expect_failure=True)
    frame_memo.FrameMemo.recall=recall
    logged=(folder/'frame_check.log').is_file() and 'first difference' in (folder/'frame_check.log').read_text(encoding='utf-8')
    off=app.incremental_frames is False
    print(f'{"ok  " if logged and off else "FAIL"} {name} corrupted cache was logged={logged} and reuse switched off={off}',flush=True)
    failures+=not (logged and off)
    step('move stand after switching off',move('STAND'),False)
    app.clear_recovery()
    return failures


def main():
    args=arguments()
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    if args.source:sys.path[0]=str(Path(args.source).resolve())
    names=args.samples or sorted(path.stem for path in SAMPLES.glob('*.ACP'))
    if args.editor:
        failures=sum(check_editor(name) for name in (args.samples or ['ZSQD']))
        print('Editor check passed' if not failures else f'Editor check FAILED: {failures}',flush=True)
        os._exit(1 if failures else 0)
    if args.child or args.digests:
        failures,_=check_sample(names[0],args)
        return 1 if failures else 0
    def run(name,source=None,digests=None):
        command=[sys.executable,str(Path(__file__).resolve()),name,'--child','--per-kind',str(args.per_kind),'--props',str(args.props)]
        if args.passes:command.append('--passes')
        if args.verbose:command.append('--verbose')
        if source:command+=['--source',source,'--digests',digests]
        result=subprocess.run(command,capture_output=True,text=True)
        lines=[line for line in (result.stdout+result.stderr).splitlines()
               if line.strip() and 'propagateSizeHints' not in line and 'qt.qpa.fonts' not in line]
        return result.returncode,lines
    # A tree without frame_memo reuses nothing, so only the comparison with a reference is left to run.
    reuse=(HERE/'frame_memo.py').is_file()
    if not reuse and not args.reference:
        print('Nothing to check: this source tree has no frame_memo.py and no --reference was given.',flush=True);return 2
    failed=False
    with ThreadPoolExecutor(max_workers=args.jobs) as pool,tempfile.TemporaryDirectory() as folder:
        jobs={name:pool.submit(run,name) for name in names} if reuse else {}
        references={}
        if args.reference:
            for name in names:
                ours=str(Path(folder)/f'{name}.new.json');theirs=str(Path(folder)/f'{name}.ref.json')
                references[name]=(pool.submit(run,name,str(HERE),ours),pool.submit(run,name,args.reference,theirs),ours,theirs)
        for name in jobs:
            code,lines=jobs[name].result()
            print('\n'.join(lines),flush=True);failed|=bool(code)
        for name,(ours_job,theirs_job,ours,theirs) in references.items():
            problems=[line for job in (ours_job,theirs_job) for line in job.result()[1]]
            try:
                new=json.loads(Path(ours).read_text(encoding='utf-8'));old=json.loads(Path(theirs).read_text(encoding='utf-8'))
            except OSError:
                print(f'{name}: reference run failed\n'+'\n'.join(problems[-6:]),flush=True);failed=True;continue
            changed=[a[0] for a,b in zip(new,old) if a!=b]
            if changed or len(new)!=len(old):failed=True
            print(f'{name}: {len(new)} full frames compared with reference, {len(changed)} differ'+(f' (first: {changed[0]})' if changed else ''),flush=True)
    print('Frame check passed' if not failed else 'Frame check FAILED',flush=True)
    return 1 if failed else 0


if __name__=='__main__':sys.exit(main())
