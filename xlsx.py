"""Reading of an Excel workbook (.xlsx / .xlsm) in pure Python (0.31.8): the sheets become tables like the CSV files.

An .xlsx file is a ZIP of XML files, so the standard library is enough (no openpyxl needed).  Only VALUES are read
(the cached result of a formula, never the formula); nothing is executed, no external link is followed.  The file
is untrusted data, so every size is limited (the packed file, every unpacked part, the number of rows, columns,
the length of a cell) and an XML part with a DOCTYPE / ENTITY declaration is refused (no entity tricks).
"""
import io
import math
import os
import posixpath
import re
import stat
import zipfile
import zlib

try:                                    # the hardened parser when it is installed (optional)
    from defusedxml import ElementTree as ET
except ImportError:                     # the standard one: DOCTYPE / ENTITY are refused in _read_part
    import xml.etree.ElementTree as ET  # noqa: S405  # nosec B405 - parts are checked in _read_part

from .utils import nonblocking_opener

EXTENSIONS = (".xlsx", ".xlsm")
MAX_PACKED = 100 * 1024 * 1024          # the file itself
MAX_PART = 400 * 1024 * 1024            # one unpacked XML part
MAX_PARTS = 2000                        # entries of the ZIP
MAX_SHEETS = 200
MAX_ROWS = 1_000_000
MAX_COLUMNS = 1000
MAX_CELL = 32768
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_REF = re.compile(r"^([A-Z]{1,3})(\d+)$")


def is_xlsx(path):
    return str(path).lower().endswith(EXTENSIONS)


def _col_index(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n - 1


def _open(path):
    try:
        fh = open(path, "rb", opener=nonblocking_opener)
    except OSError as e:
        raise ValueError(f"Cannot read the file ({e.strerror or e}): {path}") from e
    with fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("Not a regular file: " + path)
        if st.st_size > MAX_PACKED:
            raise ValueError(f"File is larger than {MAX_PACKED // (1024 * 1024)} MB - not a workbook: {path}")
        data = fh.read(MAX_PACKED + 1)
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, NotImplementedError, OSError) as e:
        raise ValueError(f"Not an Excel workbook (.xlsx): {path}") from e
    infos = zf.infolist()
    if len(infos) > MAX_PARTS or any(i.file_size > MAX_PART for i in infos):
        raise ValueError("The workbook is too large or damaged: " + path)
    return zf


def _read_part(zf, name):
    """The bytes of one part (limited again while reading: the size in the header may lie)."""
    try:
        with zf.open(name) as fh:
            raw = fh.read(MAX_PART + 1)
    except KeyError as e:
        raise ValueError(f"The workbook has no part {name}.") from e
    # damaged, encrypted or packed in an unknown way (0.33.1)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError) as e:
        raise ValueError("The workbook is too large or damaged.") from e
    if len(raw) > MAX_PART:
        raise ValueError("The workbook is too large or damaged.")
    _refuse_unsafe_xml(raw)
    return raw


_BOMS = (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")
_ENCODINGS = ("utf-8", "utf8", "us-ascii", "ascii", "iso-8859-1", "windows-1250", "windows-1252")
_DECLS = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY|ELEMENT|ATTLIST|NOTATION)", re.IGNORECASE)
_ENC = re.compile(rb"^\s*<\?xml[^>]*?encoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']", re.IGNORECASE)


def _refuse_unsafe_xml(raw):
    """No DOCTYPE / ENTITY anywhere (no entity tricks: a billion laughs, an external entity), and an encoding in
    which that search is reliable: UTF-16 / UTF-32 / EBCDIC text would hide the words from a byte search (0.31.17)."""
    if raw.startswith(_BOMS) or b"\x00" in raw[:1024]:
        raise ValueError("The workbook contains an XML part in an encoding that is not allowed.")
    m = _ENC.match(raw[:512].lstrip(b"\xef\xbb\xbf"))
    if m and m.group(1).decode("ascii").lower() not in _ENCODINGS:
        raise ValueError("The workbook contains an XML part in an encoding that is not allowed.")
    if _DECLS.search(raw):
        raise ValueError("The workbook contains an XML declaration that is not allowed.")


def _fromstring(raw):
    """The root element of an XML part that passed _refuse_unsafe_xml (defusedxml when it is installed)."""
    try:
        return ET.fromstring(raw)  # nosec B314  # noqa: S314 - DOCTYPE / ENTITY refused, encoding checked (see above)
    except ET.ParseError as e:
        raise ValueError("The workbook is too large or damaged.") from e


def _iterparse(raw):
    """The 'end' events of an XML part that passed _refuse_unsafe_xml (defusedxml when it is installed)."""
    try:
        yield from ET.iterparse(io.BytesIO(raw), events=("end",))  # nosec B314  # noqa: S314 - see _fromstring
    except ET.ParseError as e:
        raise ValueError("The workbook is too large or damaged.") from e


def _sheets(zf):
    """[(name, part)] in the order of the workbook."""
    wb = _fromstring(_read_part(zf, "xl/workbook.xml"))
    rels = _fromstring(_read_part(zf, "xl/_rels/workbook.xml.rels"))
    target = {r.get("Id"): r.get("Target", "") for r in rels.iter(_PKG_REL + "Relationship")}
    out = []
    for sh in wb.iter(_NS + "sheet"):
        if len(out) >= MAX_SHEETS:
            break
        t = target.get(sh.get(_REL + "id"), "").replace("\\", "/")
        if not t or ".." in t.split("/"):               # a sheet part never lies above its folder (0.31.18)
            continue
        part = posixpath.normpath(t.lstrip("/") if t.startswith("/") else "xl/" + t)
        out.append((sh.get("name") or f"Sheet{len(out) + 1}", part))
    return out


def sheet_names(path):
    """The names of the sheets of the workbook, in order."""
    zf = _open(path)
    with zf:
        return [n for n, _p in _sheets(zf)]


def _shared_strings(zf):
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    raw = _read_part(zf, "xl/sharedStrings.xml")
    out = []
    for si in _fromstring(raw).iter(_NS + "si"):
        out.append("".join(t.text or "" for t in si.iter(_NS + "t")))     # rich text: the runs joined
        if len(out) > 5_000_000:
            raise ValueError("The workbook has too many strings.")
    return out


def _number_text(v):
    """The text of a number cell as the CSV export would show it ('12', '1.5'; 1E-05 stays as it is)."""
    try:
        f = float(v)
    except ValueError:
        return v
    if not math.isfinite(f):                      # 'nan' / 'inf' / '1e999': left as text, never an error
        return v
    if f == int(f) and abs(f) < 1e15:
        return str(int(f))
    if sum(ch.isdigit() for ch in v.split("E")[0].split("e")[0]) > 15:
        return f"{f:.15g}"                        # Excel's own 15 digits: 0.30000000000000004 -> 0.3
    return v


def _cell_text(c, strings):
    """The text of a cell element, or None when it holds no value."""
    kind = c.get("t")
    v = c.find(_NS + "v")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in c.iter(_NS + "t"))
    if v is None or v.text is None:
        return None
    if kind == "s":
        i = int(v.text) if v.text.strip().isdigit() else -1
        return strings[i] if 0 <= i < len(strings) else None
    if kind == "b":
        return "TRUE" if v.text.strip() == "1" else "FALSE"
    if kind in ("str", "e"):
        return v.text
    return _number_text(v.text.strip())


def read_rows(path, sheet=None, max_rows=None):
    """[[text]] of a sheet (the first sheet when `sheet` is None or unknown number / name); rows without any value
    are skipped, like in a CSV table.  max_rows = a preview (the header and that many rows)."""
    zf = _open(path)
    with zf:
        sheets = _sheets(zf)
        if not sheets:
            raise ValueError("The workbook has no sheet: " + path)
        part = None
        for i, (name, p) in enumerate(sheets):
            if sheet in (name, i):
                part = p
                break
        if part is None:
            if sheet not in (None, ""):
                raise ValueError(f"The workbook has no sheet {sheet!r}: {path}")
            part = sheets[0][1]
        strings = _shared_strings(zf)
        raw = _read_part(zf, part)
    rows = []
    for _ev, row in _iterparse(raw):
        if row.tag != _NS + "row":
            continue
        cells = {}
        for c in row.iter(_NS + "c"):
            m = _REF.match(c.get("r") or "")
            col = _col_index(m.group(1)) if m else len(cells)
            if col >= MAX_COLUMNS:
                raise ValueError(f"More than {MAX_COLUMNS} columns - not a table: {path}")
            text = _cell_text(c, strings)
            if text is not None:
                if len(text) > MAX_CELL:
                    raise ValueError(f"A cell longer than {MAX_CELL} characters - not a table: {path}")
                cells[col] = text
        row.clear()
        if not any(t.strip() for t in cells.values()):
            continue
        rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
        if max_rows is not None and len(rows) > max_rows:
            break
        if len(rows) > MAX_ROWS:
            raise ValueError(f"More than {MAX_ROWS:,} rows - too large for the plugin: {path}")
    return rows
