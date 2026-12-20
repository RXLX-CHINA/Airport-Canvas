"""Runtime-only memo for derived geometry (never written into scene.data / .acp).

Outside an edit transaction results are keyed by (data identity, revision).
Inside a transaction the scene may be mutated at any time, so results are only
shared inside an explicit ``stable_scope`` -- a read-only computation such as
building the guidance network, during which the scene is not modified.
"""
import contextlib


@contextlib.contextmanager
def stable_scope(scene):
    outer = getattr(scene, '_derived_scope', None)
    if outer is None:
        scene._derived_scope = {}
    try:
        yield
    finally:
        if outer is None:
            scene._derived_scope = None


def memo(scene, name, build, token=None):
    """Return build() memoised for the current scene state.

    ``token`` is an extra identity the result depends on (compared with ``is``).
    """
    if getattr(scene, '_transaction_depth', 0):
        scope = getattr(scene, '_derived_scope', None)
        if scope is None:
            return build()
        entry = scope.get(name)
        if entry is not None and entry[0] is token:
            return entry[1]
        value = build()
        scope[name] = (token, value)
        return value
    store = scene.__dict__.setdefault('_derived_revision', {})
    key = (id(scene.data), scene.revision)
    entry = store.get(name)
    if entry is not None and entry[0] == key and entry[1] is token:
        return entry[2]
    value = build()
    store[name] = (key, token, value)
    return value



_ATOMS = (int, float, str, bool, type(None), bytes)


def clone(value):
    """Structural copy of plain JSON-like data (dict/list/tuple/scalars).

    Equivalent to copy.deepcopy for this data but several times faster; any
    other object type falls back to copy.deepcopy.
    """
    kind = type(value)
    if kind is list:
        if value and type(value[0]) is list and all(type(x) is list for x in value):
            # Point lists: [[x, y], ...] is by far the most common payload.
            try:
                if all(type(c) in (float, int) for x in value for c in x):
                    return [x[:] for x in value]
            except TypeError:
                pass
        return [clone(x) for x in value]
    if kind is dict:
        return {k: clone(x) for k, x in value.items()}
    if kind in _ATOMS:
        return value
    if kind is tuple:
        return tuple(clone(x) for x in value)
    import copy
    return copy.deepcopy(value)
