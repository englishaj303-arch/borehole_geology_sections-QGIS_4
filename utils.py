"""Small pure helpers of the plugin (no QGIS, no Qt - they are tested without QGIS, see tests/)."""
import contextlib
import os
import tempfile


def snapshot_stores(*stores):
    """Copies of dicts: the state to come back to when an operation is cancelled."""
    return [dict(s) for s in stores]


def restore_stores(stores, snapshots):
    """Put every dict of `stores` back to the content of its snapshot (the same dict objects stay,
    other parts of the plugin may hold them)."""
    if len(stores) != len(snapshots):
        raise ValueError("stores and snapshots do not match")
    for store, old in zip(stores, snapshots):
        store.clear()
        store.update(old)


@contextlib.contextmanager
def atomic_open(path, encoding="utf-8"):
    """Open a text file for writing that appears at `path` only when the `with` block ends well (it is
    written beside it under an unpredictable name and then put in place); on an error or a cancel the
    old file stays as it was and nothing is left behind."""
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix=".export_", suffix=".tmp", dir=os.path.dirname(os.path.abspath(path)))
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as f:
            yield f
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp:
            with contextlib.suppress(OSError):
                os.remove(tmp)
