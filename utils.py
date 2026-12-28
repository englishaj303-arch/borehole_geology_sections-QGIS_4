"""Small pure helpers of the plugin (no QGIS, no Qt - they are tested without QGIS, see tests/)."""
import contextlib
import csv
import io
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


def nonblocking_opener(path, flags):
    """For open(..., opener=): a pipe without a writer must not block the opening (the caller then refuses
    everything that is not a regular file)."""
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))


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
        with contextlib.suppress(OSError):          # mkstemp makes 0600: keep the mode of the old file, else 0644
            os.chmod(tmp, (os.stat(path).st_mode & 0o7777) if os.path.exists(path) else 0o644)
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp:
            with contextlib.suppress(OSError):
                os.remove(tmp)


def csv_cell(value):
    """A table cell as text; a text that a spreadsheet would take for a formula gets a leading apostrophe."""
    text = "" if value is None else str(value)
    if text[:1] in ("\t", "\r", "\n") or text.lstrip()[:1] in ("=", "+", "-", "@"):       # also " =cmd" and a tab first
        return "'" + text
    return text


def csv_text(rows):
    """Rows -> CSV text (; separated, as Excel in the Czech locale expects it)."""
    buf = io.StringIO()
    wr = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    for row in rows:
        wr.writerow([csv_cell(c) if isinstance(c, str) else c for c in row])
    return buf.getvalue()


def write_csv(path, rows):
    """Write the rows to a CSV file (UTF-8 with BOM) that appears only when it is complete."""
    with atomic_open(path, encoding="utf-8-sig") as f:
        f.write(csv_text(rows))
