"""Helpers of the own 3D viewer (see viewer3d.py).

The viewer is a self-contained HTML page (WebGL2).  The plugin opens it in the default web
browser (open_in_browser) and removes the temporary file later (cleanup_files, stop_timers);
pattern_tiles prepares the lithologic pattern tiles for the page.
"""
import atexit
import contextlib
import hmac
import http.server
import json
import secrets
import threading
import time
from urllib.parse import parse_qs, urlsplit

from qgis.PyQt.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices

from . import core, viewer3d


def pattern_tiles(codes, size=256):
    """FGDC pattern tiles for the viewer: {code: (PNG bytes of a size x size tile with the black
    pattern on a transparent background, aspect = width / height of the original tile)}."""
    from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice
    from qgis.PyQt.QtGui import QImage, QPixmap
    from . import patterns
    out = {}
    for code in set(codes):
        if code not in patterns.NAMES:
            continue
        img = QImage(patterns.tile_path(code))
        if img.isNull():
            continue
        asp = img.width() / max(img.height(), 1)
        img = img.convertToFormat(QImage.Format.Format_ARGB32).scaled(
            size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        # the thin lines of the 1200 dpi tiles get faint when shrunk (and again by the mipmaps of
        # the viewer): the same extra opacity as in the 2D sections keeps them as visible
        img = patterns.boost_lines(QPixmap.fromImage(img)).toImage()
        ba = QByteArray()
        buf = QBuffer(ba)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        try:
            saved = img.save(buf, "PNG")
        finally:
            buf.close()
        if not saved:
            core.log_warning(f"3D viewer: pattern tile {code} could not be encoded")
            continue
        out[code] = (bytes(ba.data()), asp)
    return out


_BROWSER_FILES = {}                # path -> time when the web browser was started
_BROWSER_TIMERS = {}               # path -> QTimer that deletes the file (stopped on unload)
BROWSER_KEEP_MS = 60 * 60 * 1000      # F5 in the browser must keep working for an hour


def open_in_browser(path):
    """Open the viewer file in the system browser (it starts asynchronously, so the file is
    deleted only an hour later, never at once; a file left by a QGIS closed in the meantime is
    removed by the age cleanup at the next start of the plugin or the next viewer)."""
    _register_atexit()                   # the plugin is in use again after an unload
    if not viewer3d.is_viewer_file(path):      # only the file made by write_html, nothing else
        return False
    ok = QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    if ok and path not in _BROWSER_FILES:
        _BROWSER_FILES[path] = time.time()

        def _later(p=path):
            _BROWSER_FILES.pop(p, None)
            t = _BROWSER_TIMERS.pop(p, None)
            if t is not None:
                t.deleteLater()
            viewer3d.remove_file(p)
        timer = QTimer()                  # kept here (not a bare singleShot), so unload can stop it
        timer.setSingleShot(True)
        timer.timeout.connect(_later)
        _BROWSER_TIMERS[path] = timer
        timer.start(BROWSER_KEEP_MS)
    return ok


def cleanup_files(min_age=15.0):
    """Plugin unload / QGIS exit: delete the files given to a web browser at least `min_age`
    seconds ago (the browser has read them by then; F5 after QGIS is closed needs 'Save as HTML');
    younger ones are left to the timer / the age cleanup, so they never stay for hours."""
    now = time.time()
    for p, t in list(_BROWSER_FILES.items()):
        if now - t >= min_age:
            _BROWSER_FILES.pop(p, None)
            _stop_timer(p)
            viewer3d.remove_file(p)


def _stop_timer(path):
    timer = _BROWSER_TIMERS.pop(path, None)
    if timer is not None:
        with contextlib.suppress(RuntimeError):          # the C++ object may be gone already
            timer.stop()
            timer.deleteLater()


# ------------------------------------------------------------------ bridge: the viewer -> QGIS (0.29.0)
class _BridgeHandler(http.server.BaseHTTPRequestHandler):
    """The two requests the 3D viewer (a page opened from a file in the web browser) makes:
    GET /api/ping?t=<token> and POST /api/create-section?t=<token> (the body is the JSON definition of a 2D
    section; /api/create-sections takes a list of them, 0.29.1), sent as text/plain so that the browser makes no
    preflight request.  Anything else is refused."""
    server_version = "BoreholeBridge"
    protocol_version = "HTTP/1.0"
    timeout = 10                                    # a stalled client does not hold a thread for ever

    def log_message(self, *args):                   # no output into the QGIS console
        return

    def _cors(self):
        """Only the origin that passed _checks() (a file: page has the origin 'null') - never '*'."""
        origin = (self.headers.get("Origin") or "null").replace("\r", "").replace("\n", "")     # no header injection
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")

    def _reply(self, code, obj=None):
        body = json.dumps(obj if obj is not None else {}).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "no-referrer")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _checks(self, need_token=True):
        """None when the request is acceptable, else (status, message)."""
        bridge = self.server.bridge
        if self.headers.get("Host", "") not in (f"127.0.0.1:{bridge.port}", f"localhost:{bridge.port}"):
            return 403, "Wrong host."                  # DNS rebinding
        origin = self.headers.get("Origin")
        if origin not in (None, "null") and not origin.startswith("file://"):
            return 403, "A web site may not use this address."
        if need_token:
            query = parse_qs(urlsplit(self.path).query)
            if not bridge.token_ok((query.get("t") or [""])[0]):
                return 403, "Wrong token (open the viewer from QGIS again)."
        return None

    def do_OPTIONS(self):                           # a preflight (some browsers make one in spite of text/plain)
        bad = self._checks(need_token=False)
        if bad:
            return self._reply(bad[0], {"error": bad[1]})
        self.send_response(204)
        self._cors()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        if self.headers.get("Access-Control-Request-Private-Network", "").lower() == "true":
            self.send_header("Access-Control-Allow-Private-Network", "true")     # only when it was asked for
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        bad = self._checks()
        if bad:
            return self._reply(bad[0], {"error": bad[1]})
        if urlsplit(self.path).path != "/api/ping":
            return self._reply(404, {"error": "Unknown address."})
        self._reply(200, {"ok": True, "plugin": "borehole_sections"})

    def do_POST(self):
        bad = self._checks()
        if bad:
            return self._reply(bad[0], {"error": bad[1]})
        slots = self.server.bridge.slots                  # 0.30.11: at most a few requests at a time
        if not slots.acquire(blocking=False):
            return self._reply(429, {"error": "Too many requests at once - try again."})
        try:
            self._post()
        finally:
            slots.release()

    def _post(self):
        path = urlsplit(self.path).path
        if path not in ("/api/create-section", "/api/create-sections", "/api/preview-section"):
            return self._reply(404, {"error": "Unknown address."})
        preview = path.endswith("preview-section")          # 0.30.4: the cut comes back to the viewer
        batch = path.endswith("sections")           # 0.29.1: the checked sections of the list of the viewer
        try:
            size = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._reply(411, {"error": "Content-Length is required."})
        if size < 0 or size > (viewer3d.MAX_BATCH_BYTES if batch else viewer3d.MAX_SECTION_BYTES):
            return self._reply(413, {"error": "The section definition is too large."})
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:                    # the connection closed before the whole body arrived
                return self._reply(400, {"error": "Incomplete request body."})
            req = viewer3d.parse_sections_json(raw) if batch else viewer3d.parse_section_json(raw)
        except ValueError as e:
            return self._reply(400, {"error": str(e)})
        except OSError:                             # the client stopped sending: the read timed out (0.31.16)
            with contextlib.suppress(OSError):
                self._reply(408, {"error": "The request was not sent in time."})
            return None
        if preview:
            holder = {"event": threading.Event(), "result": None}
            self.server.bridge.preview_requested.emit(req, holder)      # computed in the main thread of QGIS
            if not holder["event"].wait(120):
                return self._reply(504, {"error": "QGIS did not answer in time."})
            res = holder["result"] or {"error": "No answer."}
            return self._reply(400 if "error" in res else 200, res)
        signal = self.server.bridge.received_batch if batch else self.server.bridge.received
        signal.emit(req)                            # queued to the main thread of QGIS
        self._reply(202, {"ok": True})


class _CappedServer(http.server.ThreadingHTTPServer):
    """A thread per connection like ThreadingHTTPServer, but at most MAX_THREADS at once: a local process that
    opens thousands of connections (or slow clients) cannot make thousands of threads (0.31.9)."""
    MAX_THREADS = 32

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._threads = threading.BoundedSemaphore(self.MAX_THREADS)

    def process_request(self, request, client_address):
        if not self._threads.acquire(blocking=False):
            self.shutdown_request(request)               # too many connections: this one is dropped
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._threads.release()


class SectionBridge(QObject):
    """A tiny HTTP server on 127.0.0.1 (a random free port, a daemon thread) that takes the definition of a 2D
    section from the 3D viewer in the web browser.  Every opened viewer file gets its own random token
    (new_token); the last few are valid.  `received` is emitted in the main thread with the CHECKED definition
    (viewer3d.validate_section_request)."""
    received = pyqtSignal(object)
    received_batch = pyqtSignal(object)         # the checked sections of the list (0.29.1)
    preview_requested = pyqtSignal(object, object)     # (definition, holder): the cut shown in the viewer (0.30.4)
    MAX_TOKENS = 8

    def __init__(self):
        super().__init__()
        self._tokens = []
        self._lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(4)       # concurrent POST requests (each one holds a thread)
        self.server = _CappedServer(("127.0.0.1", 0), _BridgeHandler)
        self.server.daemon_threads = True
        self.server.bridge = self
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, name="borehole-section-bridge",
                                       daemon=True)
        self.thread.start()

    def new_token(self):
        token = secrets.token_urlsafe(24)
        with self._lock:
            self._tokens = (self._tokens + [token])[-self.MAX_TOKENS:]
        return token

    def token_ok(self, given):
        if not isinstance(given, str) or not given:
            return False
        with self._lock:
            return any(hmac.compare_digest(given.encode("utf-8", "replace"), t.encode("ascii"))
                       for t in self._tokens)

    def stop(self):
        with contextlib.suppress(OSError, RuntimeError):
            self.server.shutdown()
            self.server.server_close()


_BRIDGE = [None]


def section_bridge():
    """The one bridge of this QGIS session (started at the first call); None when no local socket can be opened
    (the viewer then offers only the file *.section3d.json)."""
    if _BRIDGE[0] is None:
        try:
            _BRIDGE[0] = SectionBridge()
        except OSError as e:
            core.log_warning(f"3D viewer: the local bridge to QGIS could not be started ({e}); "
                             "sections are exchanged by a file")
            return None
    return _BRIDGE[0]


def stop_bridge():
    if _BRIDGE[0] is not None:
        _BRIDGE[0].stop()
        _BRIDGE[0] = None


_ATEXIT = [False]


def _register_atexit():
    """cleanup_files at the end of QGIS (once; stop_timers takes it back when the plugin is
    unloaded, so a reloaded module does not leave a second registration behind)."""
    if not _ATEXIT[0]:
        atexit.register(cleanup_files)
        atexit.register(stop_bridge)
        _ATEXIT[0] = True


def stop_timers():
    """Plugin unload: stop every pending deletion timer (nothing of the plugin stays in the Qt
    event loop); the files they would delete are removed by cleanup_files or, when they are
    younger than its limit, by the age cleanup at the next start."""
    for p in list(_BROWSER_TIMERS):
        _stop_timer(p)
    stop_bridge()
    if _ATEXIT[0]:
        atexit.unregister(cleanup_files)
        atexit.unregister(stop_bridge)
        _ATEXIT[0] = False


_register_atexit()                   # QGIS closed without unloading the plugin
