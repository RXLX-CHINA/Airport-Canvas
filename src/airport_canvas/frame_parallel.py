"""Process-parallel stages of a frame build (runtime only, no project data change).

Shapely/Python work in one process is serialised by the GIL, so the two large
stages of the display list that do not depend on the rest of the frame --
pavement edge/shoulder ink and road paint -- run in worker processes while the
frame thread composes everything else.  Workers receive plain JSON-like scene
data (without embedded reference pictures) and run exactly the same functions
as the inline path, so the result is identical; any failure falls back to the
inline computation.
"""
import os
import threading

_pool = None
_lock = threading.Lock()
_disabled = False
MIN_ASSETS = 150


def enabled():
    return not _disabled and os.environ.get('AC_PARALLEL', '1') != '0'


def worth(scene):
    return (enabled() and getattr(scene, 'parallel_frames', False)
            and not getattr(scene, '_transaction_depth', 0)
            and len(scene.assets) >= getattr(scene, 'parallel_min_assets', MIN_ASSETS))


def pool():
    global _pool, _disabled
    if not enabled():
        return None
    with _lock:
        if _pool is None:
            try:
                import multiprocessing
                from concurrent.futures import ProcessPoolExecutor
                workers = max(1, min(3, (os.cpu_count() or 2) - 1))
                _pool = ProcessPoolExecutor(max_workers=workers,
                                            mp_context=multiprocessing.get_context('spawn'),
                                            initializer=_worker_init)
                import atexit
                atexit.register(shutdown)
            except Exception:
                _disabled = True
                return None
        return _pool


def disable():
    global _pool, _disabled
    _disabled = True
    with _lock:
        pool_, _pool = _pool, None
    if pool_ is not None:
        try:
            pool_.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


def warm_up():
    """Start the workers early so the first edit does not pay their start-up."""
    p = pool()
    if p is None:
        return
    try:
        for _ in range(3):
            p.submit(_ready)
    except Exception:
        disable()


def shutdown(wait=False):
    global _pool
    with _lock:
        pool_, _pool = _pool, None
    if pool_ is not None:
        try:
            pool_.shutdown(wait=wait, cancel_futures=True)
        except Exception:
            pass


def lite(data):
    """Scene data for a worker: the embedded reference pictures are not needed."""
    if data.get('bitmap_layers'):
        return dict(data, bitmap_layers={})
    return data


def submit(function, *args):
    p = pool()
    if p is None:
        return None
    try:
        return p.submit(function, *args)
    except Exception:
        disable()
        return None


def result(future, fallback):
    if future is None:
        return fallback()
    from concurrent.futures import CancelledError
    from concurrent.futures.process import BrokenProcessPool
    try:
        return future.result()
    except (BrokenProcessPool, CancelledError, OSError):
        disable()  # the worker processes are unusable: stay inline from now on
        return fallback()
    except Exception:
        return fallback()  # the stage itself failed: the inline path reports it


# ---------------------------------------------------------------- worker side
def _worker_init():
    """A worker never outlives the editor, even if the editor is killed."""
    import multiprocessing
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch():
        try:
            parent.join()
        finally:
            os._exit(0)
    threading.Thread(target=watch, name='parent-watch', daemon=True).start()


def _ready():
    import scene_render  # noqa: F401  (imports shapely and the geometry modules)
    return os.getpid()


def _scene(data):
    from airport_scene import AirportScene
    scene = AirportScene(data, share_data=True, validate=False)
    scene.multicore_enabled = False
    scene.parallel_frames = False
    return scene


def task_ink(data, surfaces, holds):
    from scene_render import _compute_ink
    return _compute_ink(_scene(data), surfaces, holds, False)


def prefetch_surfaces(scene):
    """Start the pavement surface build for this scene state in a worker."""
    key = (id(scene.data), scene.revision)
    cached = getattr(scene, '_surface_geometry49', None)
    if cached and cached[0] == key:
        return
    if worth(scene) and '_surface_job' not in scene.__dict__:
        job = submit(task_surfaces, lite(scene.data))
        if job is not None:
            scene._surface_job = ((id(scene.data), scene.revision), job)


def task_surfaces(data):
    from scene_render import _build_surface_geometry
    return _build_surface_geometry(_scene(data))


def task_directions(data):
    import directions20_18
    return directions20_18.generated(_scene(data))


def task_terminal_items(data):
    import terminal19
    return terminal19.items(_scene(data))


def task_road_paint(data, stand_designs):
    from roads10 import paint
    return paint(_scene(data), stand_designs)
