"""Local-only PDF workspace. The browser sends edits, never a filesystem path."""
import argparse
import base64
import io
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field

import pymupdf as fitz
from flask import Flask, Response, abort, jsonify, request, send_from_directory
from PIL import Image
from werkzeug.exceptions import HTTPException

import motor
import ocr_local
import ai_engine
import semantic
import pdf_tools
import forms_pdf
import tables_pdf
import embedded
import conversions

ROOT = Path(__file__).resolve().parent
app = Flask(__name__, static_folder=None)
app.config.update(MAX_CONTENT_LENGTH=180 * 1024**2, TRUSTED_HOSTS=["127.0.0.1", "localhost"])
LOCK = threading.RLock()
last_seen = time.monotonic()


@dataclass
class Document:
    data: bytes
    password: str
    name: str
    pages: list = field(default_factory=list)
    index: list = field(default_factory=list)
    scans: dict = field(default_factory=dict)
    seen: float = field(default_factory=time.monotonic)

    def open(self):
        doc = fitz.open(stream=self.data, filetype="pdf")
        if doc.needs_pass or self.password:
            auth = doc.authenticate(self.password)
            if not auth:
                doc.close()
                abort(401, "Este PDF requiere una contraseña válida.")
        else:
            auth = 1
        if not doc.permissions & fitz.PDF_PERM_MODIFY and not auth & 4:
            doc.close()
            abort(401, "Se requiere la contraseña de propietario para modificar este archivo.")
        return doc


documents: dict[str, Document] = {}


@app.before_request
def guard():
    global last_seen
    if request.path.startswith("/api/"):
        if (request.headers.get("X-Pliego") != "1" or
                request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none") or
                request.headers.get("Origin", request.host_url[:-1]) != request.host_url[:-1]):
            abort(403, "Solicitud externa bloqueada.")
        last_seen = time.monotonic()


@app.after_request
def secure(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; "
                                                  "style-src 'self' 'unsafe-inline'; object-src 'none'; "
                                                  "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
    return response


@app.errorhandler(Exception)
def error(exc):
    if isinstance(exc, HTTPException):
        msg = "El archivo supera el límite de 180 MB." if exc.code == 413 else exc.description
        return jsonify(error=msg), exc.code
    if isinstance(exc, (fitz.FileDataError, fitz.EmptyFileError)):
        return jsonify(error="No se pudo abrir este PDF. Revisa que sea un archivo válido."), 422
    if request.path.startswith("/api/ai/") and not isinstance(exc, ValueError):
        return jsonify(error="No se pudo obtener una respuesta. Comprueba el modelo y la conexión."), 502
    if isinstance(exc, (ValueError, RuntimeError)):
        return jsonify(error=str(exc)[:280] or "Contenido PDF incompatible."), 422
    if not getattr(sys, "frozen", False):
        app.logger.exception("Error de procesamiento")
    return jsonify(error="Error al procesar el documento. El original sigue intacto."), 422


@app.get("/")
def index():
    return send_from_directory(ROOT / "web", "index.html")


@app.get("/assets/<path:name>")
def static_asset(name):
    return send_from_directory(ROOT / "web" / "assets", name)


def public(blocks):
    return [{k: v for k, v in b.items() if not k.startswith("_")} for b in blocks]


def lookup(key):
    session = documents.get(key)
    if session is None:
        abort(410, "La sesión se cerró. Vuelve a abrir el PDF.")
    session.seen = time.monotonic()
    return session


@app.post("/api/open")
def load():
    with LOCK:
        kind = request.form.get("kind")
        if kind == "demo":
            name = "Casa del Valle.pdf"
            data = (ROOT / "assets" / "demo.pdf").read_bytes()
        elif kind == "structure":
            name = "Taller de arquitectura.pdf"
            data = (ROOT / "assets" / "estructura.pdf").read_bytes()
        elif kind == "blank":
            name = "Sin título.pdf"
            with fitz.open() as blank:
                blank.new_page(width=595.276, height=841.89)
                data = blank.tobytes()
        else:
            source = request.files["file"]
            name = Path(source.filename or "Documento.pdf").name
            data = source.read()
        return jsonify(register_pdf(data, name, request.form.get("password", "")))


def register_pdf(data, name, password):
    """Index a complete revision before switching the editor to it. Caller holds LOCK."""
    if b"%PDF-" not in data[:1024]:
        abort(422, "Selecciona un archivo PDF válido.")
    session = Document(data, password, name)
    with session.open() as doc:
        if len(doc) < 1:
            abort(422, "El documento no contiene páginas.")
        protected = doc.xref_get_key(-1, "Encrypt")[0] != "null"
        if pdf_tools._signed(doc, data):
            abort(422, "El PDF tiene una firma digital. Usa una copia sin firmar para editar.")
        for page in doc:
            if page.rect.is_empty or page.rect.is_infinite:
                abort(422, "Se encontró una página con dimensiones inválidas.")
            items = motor.extract(page)
            # Resources may be shared with a duplicate page. Only count images
            # actually drawn here, including inline images with no resource ID.
            images = embedded.placements(page)
            fields = forms_pdf.extract(page) if doc.is_form_pdf else []
            session.pages.append(dict(src=page.number, w=page.rect.width, h=page.rect.height,
                                      fields=fields, blocks=public(items), hasImages=bool(images), images=images,
                                      blank=not (items or fields or images or page.get_contents() or page.first_annot)))
            session.index.append({block["id"]: block for block in items})
    key = secrets.token_urlsafe(24)
    for old, item in list(documents.items()):
        if time.monotonic() - item.seen > 7200:
            documents.pop(old)
    documents[key] = session
    return dict(key=key, name=name, pages=session.pages, fonts=motor.FONT_FAMILIES,
                protected=protected, bytes=len(data))


@app.post("/api/ping")
def ping():
    with LOCK:
        for key in request.json.get("keys", [request.json.get("key")]):
            session = documents.get(key)
            if session:
                session.seen = time.monotonic()
    return "", 204


@app.post("/api/close")
def close():
    with LOCK:
        for key in request.json.get("keys", [request.json.get("key")]):
            documents.pop(key, None)
    return "", 204


@app.post("/api/original")
def original():
    return Response(lookup(request.json["key"]).data, mimetype="application/pdf")


def source_index(session, src):
    if type(src) is not int or not 0 <= src < len(session.pages):
        abort(422, "Página de origen inválida.")
    return src


@app.post("/api/ocr-images")
def ocr_images():
    """Insert pending images into a temporary PDF base, leaving text and form edits live."""
    req = request.json
    with LOCK:
        session = lookup(req["key"])
        sources = []
        with session.open() as doc:
            for sheet in req["pages"]:
                src = sheet["src"]
                if src is None:
                    page = blank(doc, sheet)
                else:
                    src = source_index(session, src)
                    if sheet.get("duplicate"):
                        if next(doc[src].widgets(), None):
                            abort(422, "No se puede duplicar una página de formulario.")
                        doc.fullcopy_page(src)
                        src = len(doc) - 1
                    page = doc[src]
                images = sheet["items"]
                if not (images or sheet.get("imageEdits")) or any(item.get("kind") != "image" for item in images):
                    abort(422, "La página no contiene imágenes nuevas.")
                paint(page, session, {"src": None, "items": images, "imageEdits": sheet.get("imageEdits")}, True)
                sources.append(page.number)
            data = doc.tobytes(garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
        revision = register_pdf(data, session.name, session.password)
        # Existing OCR caches on unaffected sheets remain valid. The session
        # is committed by the client only after successful recognition.
        target = documents[revision["key"]]
        target.scans = {k: v for k, v in session.scans.items() if k[0] not in sources}
        return jsonify(document=revision, sources=sources)


@app.post("/api/ocr")
def ocr():
    with LOCK:
        req = request.json
        session = lookup(req["key"])
        src = source_index(session, req["src"])
        mixed = bool(session.pages[src]["blocks"])
        if mixed and (not session.pages[src]["hasImages"] or req.get("mixed") is not True):
            abort(422, "La página ya contiene texto digital.")
        lang = req.get("lang", "spa+eng")
        mode = req.get("mode", "auto")
        if lang not in ("spa", "eng", "spa+eng") or mode not in ("auto", "foto", "papel"):
            abort(422, "Elige un idioma y tipo de fondo disponibles.")
        token = (src, lang, mode)
        if token not in session.scans:
            with session.open() as doc:
                page = doc[src]
                blocks = ocr_local.recognize(page, lang, mode)
                if mixed:
                    blocks = ocr_local.mixed_scan(page, blocks, session.pages[src]["blocks"])
                session.scans[token] = {b["id"]: b for b in blocks}
        if not mixed:
            session.index[src] = session.scans[token]
        return jsonify(blocks=public(session.scans[token].values()))


def index_for(session, spec):
    src = source_index(session, spec["src"])
    if spec.get("ocr"):
        token = (src, spec["ocr"], spec.get("ocrMode", "auto"))
        if token not in session.scans:
            abort(422, "Falta el reconocimiento de la página. Vuelve a abrir el proyecto.")
        if session.pages[src]["blocks"]:
            return {**session.index[src], **session.scans[token]}
        return session.scans[token]
    return session.index[src]


@app.post("/api/tables")
def tables():
    with LOCK:
        req = request.json
        session = lookup(req["key"])
        idx = index_for(session, req)
        with session.open() as doc:
            found = tables_pdf.detect(doc[req["src"]], list(idx.values()))
        return jsonify(tables=found)


def num(value, lo, hi):
    if not isinstance(value, (float, int)) or not math.isfinite(value) or not lo <= value <= hi:
        abort(422, "Tamaño o posición fuera de rango.")
    return value


def place(page, change):
    x, y = num(change["x"], -100000, 100000), num(change["y"], -100000, 100000)
    w, h = num(change["w"], .01, 100000), num(change["h"], .01, 100000)
    return fitz.Rect(x, y, x + w, y + h) * page.derotation_matrix


def paint(page, session, spec, draw):
    embedded.edit(page, spec.get("imageEdits"))
    src = spec["src"]
    if src is not None:
        idx = index_for(session, spec)
        if any(key not in idx for key in spec["hidden"]):
            abort(422, "Falta el texto de origen. Vuelve a abrir el documento.")
        originals = [idx[key] for key in set(spec["hidden"])]
        if originals:
            if any(page.annots(types=[fitz.PDF_ANNOT_REDACT])):
                abort(422, "La página tiene censuras pendientes. Resuélvelas antes de editar el texto.")
            digital = [b for b in originals if not b.get("ocr")]
            scanned = [b for b in originals if b.get("ocr")]
            if digital:
                motor.remove(page, digital)
            if scanned:
                motor.remove_invisible(page, scanned)
                ocr_local.erase(page, scanned)
    if spec.get("fields"):
        forms_pdf.apply(page, spec["fields"])
    if spec.get("newFields"):
        forms_pdf.create(page, spec["newFields"])
    if not draw:
        return
    blocks = []
    for item in spec["items"]:
        rect = place(page, item)
        kind = item.get("kind", "text")
        if kind == "image":
            raw = base64.b64decode(item["data"].split(",", 1)[1], validate=True)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ("JPEG", "PNG") or im.width * im.height > 36_000_000:
                    abort(422, "Usa una imagen PNG o JPG de hasta 36 megapíxeles.")
                im.verify()
            page.insert_image(rect, stream=raw, rotate=page.rotation, keep_proportion=False)
        elif kind == "mark":
            color = bytes.fromhex(item["color"][1:])
            page.draw_rect(rect, color=None, fill=tuple(v / 255 for v in color),
                           fill_opacity=.38, width=0)
        else:
            if (item["font"] not in motor.FONT_FAMILIES or
                    not re.fullmatch(r"#[0-9a-fA-F]{6}", item["color"])):
                abort(422, "Revisa la fuente y el color del texto.")
            num(item["size"], .1, 3000)
            num(item["lineHeight"], .1, 10)
            num(item.get("letterSpacing", 0), -50, 100)
            if item["text"].strip():
                blocks.append(item)
    if blocks:
        motor.draw(page, blocks)


def blank(doc, spec):
    return doc.new_page(width=num(spec["w"], 1, 100000), height=num(spec["h"], 1, 100000))


@app.post("/api/render")
def render():
    with LOCK:
        req = request.json
        session = lookup(req["key"])
        spec = req["page"]
        with session.open() as doc:
            src = spec["src"]
            page = doc[source_index(session, src)] if src is not None else blank(doc, spec)
            paint(page, session, spec, req.get("preview", False))
            scale = min(num(req["scale"], .001, 12), 6400 / max(page.rect.width, page.rect.height),
                        math.sqrt(16_000_000 / page.rect.get_area()))
            pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            return Response(pixmap.tobytes("png"), mimetype="image/png")


@app.post("/api/export")
def export():
    req = request.json
    data = export_pdf(lookup(req["key"]), req["pages"])
    return Response(data, mimetype="application/pdf")


def export_pdf(session, specs):
    with LOCK:
        if not specs:
            abort(422, "Incluye al menos una página.")
        if (len(specs) == len(session.pages) and
                all(p["src"] == i and not p["hidden"] and not p["items"] and not p.get("ocr")
                    and not p.get("fields") and not p.get("newFields") and not p.get("imageEdits")
                    for i, p in enumerate(specs))):
            return session.data
        with session.open() as doc:
            order = []
            # MuPDF select() removes the AcroForm dictionary. Keep original field
            # references intact even when inserting new pages between old ones.
            fields = {p.number for p in doc if next(p.widgets(), None) is not None} if doc.is_form_pdf else set()
            for spec in specs:
                src = spec["src"]
                if src is None:
                    order.append(blank(doc, spec).number)
                elif source_index(session, src) in order:
                    if src in fields:
                        abort(422, "No se puede duplicar una página con campos de formulario. Deshaz la duplicación.")
                    doc.fullcopy_page(src)
                    order.append(len(doc) - 1)
                else:
                    order.append(src)
            if fields and order != list(range(len(doc))):
                if fields.difference(order):
                    abort(422, "Faltan páginas con campos de formulario. Restáuralas o usa Extraer páginas.")
                current = list(range(len(doc)))
                for target, source in enumerate(order):
                    pos = current.index(source, target)
                    if pos != target:
                        doc.move_page(pos, target)
                        current.insert(target, current.pop(pos))
                if len(order) < len(doc):
                    doc.delete_pages(len(order), len(doc) - 1)
            elif order != list(range(len(doc))):
                doc.select(order)
            for i, spec in enumerate(specs):
                page = doc[i]
                searchable = []
                if spec.get("ocr") and spec["src"] is not None and not any(
                        span.get("type") == 3 for span in page.get_texttrace()):
                    # Preserve unmodified scans visually while making the recognized
                    # lines searchable. Never overlay an existing OCR text layer.
                    idx = index_for(session, spec)
                    searchable = [b for b in idx.values() if b.get("ocr") and b["id"] not in spec["hidden"]]
                paint(page, session, spec, True)
                if searchable:
                    motor.draw(page, searchable, invisible=True)
            if not doc.is_form_pdf and any(p.get("ocr") or any(b.get("kind", "text") == "text" for b in p["items"]) for p in specs):
                doc.subset_fonts()
            data = doc.tobytes(garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
        return data


@app.post("/api/convert")
def convert():
    req = request.json
    with LOCK:
        session = lookup(req["key"])
        with session.open() as source:
            if not source.permissions & fitz.PDF_PERM_COPY and not source.authenticate(session.password) & 4:
                abort(403, "Este documento requiere permiso para copiar el contenido.")
        data = export_pdf(session, req["pages"])
        with fitz.open("pdf", data) as doc:
            if doc.needs_pass and not doc.authenticate(session.password):
                abort(401, "No se pudo abrir la versión editada.")
            content, mime = conversions.convert(doc, req)
        return Response(content, mimetype=mime)


@app.post("/api/tools")
def tools():
    session = lookup(request.form["key"])
    specs = json.load(request.files["pages"])
    extra = request.files.get("extra")
    options = json.loads(request.form["options"])
    with LOCK:
        data = export_pdf(session, specs)
        result = pdf_tools.process(data, request.form["action"], options,
                                   extra.read() if extra else None, session.password)
        if isinstance(result, dict):
            return jsonify(result)
        if request.form.get("apply") == "1":
            action = request.form["action"]
            if action == "compress" and len(result) >= len(data):
                return jsonify(unchanged=True)
            password = options["password"] if action == "protect" else session.password
            focus = request.form.get("current", type=int)
            if action in ("rotate", "number", "watermark"):
                selected = pdf_tools._selection(options.get("range", ""), len(specs))
                if focus not in selected:
                    focus = selected[0]
            revision = register_pdf(result, session.name, password)
            return jsonify(document=revision, previous=len(data), focus=focus)
    return Response(result, mimetype="application/pdf", headers={"X-Original-Size":str(len(data))})


@app.post("/api/ai/catalog")
def catalog():
    lookup(request.json["key"])
    result = ai_engine.catalog()
    result["embeddings"] = semantic.models() if not result.get("ollamaError") else []
    return jsonify(result)


@app.post("/api/ai/search")
def search():
    req = request.json
    lookup(req["key"])
    return jsonify(hits=semantic.search(req["model"], req["query"], req["chunks"]))


@app.post("/api/ai/generate")
def generate():
    req = request.json
    lookup(req["key"])
    # Never give the provider a session object, document bytes or file names.
    args = {k:req[k] for k in ("provider", "model", "apiKey", "task", "instruction",
                              "context", "allowCloud") if k in req}
    return jsonify(ai_engine.generate(args))


DESKTOP = {"dirty": False}

# Marca de la edición Arco y Flecha. El código interno conserva los nombres de Pliego.
APP_NAME = "Arco y Flecha"
WINDOW_TITLE = "Arco y Flecha · FLECHAS AUTOMATE"
SETTINGS = Path(os.environ.get("APPDATA") or Path.home()) / "Arco y Flecha" / "ajustes.json"
THEMES = ("light", "dark", "sistema")


def load_settings():
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def saved_theme():
    theme = load_settings().get("tema")
    return theme if theme in THEMES else "sistema"


def windows_dark():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


@app.post("/api/desktop/close")
def desktop_close():
    """Answer of the in-app close dialog: export then close, close without saving, or keep open."""
    action = (request.json or {}).get("action")
    if action not in ("export", "discard", "cancel") or not DESKTOP.get("close"):
        abort(400, "Acción no válida.")
    if action == "discard":
        DESKTOP["close"]()
    else:
        # "export": the next download closes the window once it is saved on disk.
        DESKTOP["export_then_close"] = action == "export"
    return "", 204


@app.post("/api/desktop/theme")
def desktop_theme():
    """Remember the light/dark choice on this PC; WebView2 runs in private mode."""
    theme = (request.json or {}).get("theme")
    if theme not in THEMES:
        abort(400, "Tema no válido.")
    settings = load_settings()
    settings["tema"] = theme
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    if DESKTOP.get("title_bar"):
        DESKTOP["title_bar"](theme)
    return "", 204


@app.post("/api/desktop/dirty")
def desktop_dirty():
    """The desktop window cannot run beforeunload, so the editor reports unsaved changes here."""
    DESKTOP["dirty"] = bool(request.json.get("dirty"))
    return "", 204


def wait_until_ready(url, timeout=30):
    from urllib.request import urlopen
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1) as res:
                if res.status == 200:
                    return
        except OSError:
            time.sleep(.1)
    raise RuntimeError(f"El servidor local de {APP_NAME} no respondió a tiempo.")


def desktop():
    """Native window (WebView2) over a private server on a free loopback port."""
    import webview
    from waitress import create_server
    server = create_server(app, host="127.0.0.1", port=0, threads=4)
    url = f"http://127.0.0.1:{server.effective_port}/"
    threading.Thread(target=server.run, name="pliego-server", daemon=True).start()
    wait_until_ready(url)
    # WebView2 cancels <a download> unless allowed; pywebview then asks where to save
    # with the native Windows dialog.
    webview.settings["ALLOW_DOWNLOADS"] = True
    theme = saved_theme()
    dark = theme == "dark" or (theme == "sistema" and windows_dark())
    window = webview.create_window(WINDOW_TITLE, url + "?ejemplo=estructura&tema=" + theme,
                                   width=1280, height=800,
                                   min_size=(900, 600), resizable=True, maximized=False,
                                   text_select=True, zoomable=True,
                                   background_color="#15171C" if dark else "#FFFFFF")

    # The title bar follows the editor's theme, not only Windows', when chosen by hand.
    from webview.platforms.winforms import BrowserView
    form_class = BrowserView.BrowserForm
    system_dark = form_class.is_dark_theme

    def is_dark_theme(form):
        chosen = saved_theme()
        return system_dark(form) if chosen == "sistema" else chosen == "dark"

    form_class.is_dark_theme = is_dark_theme

    def title_bar(_theme):
        from System import Action
        form = BrowserView.instances.get(window.uid)
        if form is not None:
            form.Invoke(Action(form.update_title_bar_theme))

    DESKTOP["title_bar"] = title_bar

    levels = (.25, .33, .5, .67, .75, .8, .9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4, 5)

    def ui_zoom(step):
        """Ctrl + / Ctrl − / Ctrl 0 for the whole window, with the same steps as Edge and Chrome.
        WebView2 browser shortcuts stay off so F5 or Ctrl+R cannot reload and lose the work."""
        from System import Action
        from webview.platforms.winforms import BrowserView
        form = BrowserView.instances[window.uid]
        view = form.browser.webview

        def apply():
            now = view.ZoomFactor
            if step == 0:
                view.ZoomFactor = 1.0
            elif step > 0:
                view.ZoomFactor = next((z for z in levels if z > now + .001), levels[-1])
            else:
                view.ZoomFactor = next((z for z in reversed(levels) if z < now - .001), levels[0])
        form.Invoke(Action(apply))
        return view.ZoomFactor

    window.expose(ui_zoom)

    def close_now():
        DESKTOP["force_close"] = True
        threading.Thread(target=window.destroy, daemon=True).start()

    DESKTOP["close"] = close_now

    def run_js(code):
        # evaluate_js waits for the page: never call it from the UI thread.
        def run():
            try:
                return window.evaluate_js(code)
            except Exception:
                return None
        threading.Thread(target=run, daemon=True).start()

    def ask_to_close():
        """In-app dialog (follows the light/dark theme); native one only if the page cannot show it."""
        try:
            shown = window.evaluate_js("window.arcoPedirCierre ? window.arcoPedirCierre() : false")
        except Exception:
            shown = False
        if shown is not True and window.create_confirmation_dialog(
                APP_NAME, f"Hay cambios sin exportar. ¿Cerrar {APP_NAME} de todos modos?"):
            close_now()

    def closing():
        if DESKTOP.get("force_close") or not DESKTOP["dirty"]:
            return True
        threading.Thread(target=ask_to_close, daemon=True).start()
        return False

    window.events.closing += closing

    # "Exportar y cerrar": close only after the PDF is saved; keep the window if the user
    # cancels the save dialog or the download fails.
    from webview.platforms.edgechromium import EdgeChrome
    download_starting = EdgeChrome.on_download_starting

    def on_download_starting(self, sender, args):
        download_starting(self, sender, args)
        if not DESKTOP.pop("export_then_close", False):
            return
        if args.Cancel:
            run_js("window.arcoExportacionCancelada && window.arcoExportacionCancelada()")
            return
        operation = args.DownloadOperation

        def state_changed(_sender, _event):
            state = str(operation.State)
            if state == "Completed":
                close_now()
            elif state == "Interrupted":
                run_js("window.arcoExportacionCancelada && window.arcoExportacionCancelada()")

        operation.StateChanged += state_changed

    EdgeChrome.on_download_starting = on_download_starting
    try:
        # Frozen .exe: pywebview takes the window icon from the executable itself.
        source_icon = ROOT / "marca" / "icono.ico"
        webview.start(gui="edgechromium", icon=str(source_icon) if source_icon.is_file() else None)
    finally:
        server.close()
        # pythonnet and waitress worker threads must not keep the process alive.
        os._exit(0)


def main():
    from waitress import create_server
    parser = argparse.ArgumentParser(description=f"{APP_NAME} · Editor de PDF local")
    parser.add_argument("--port", type=int, default=5193 if getattr(sys, "frozen", False) else 5186)
    parser.add_argument("--server", action="store_true",
                        help=f"Sin ventana: servidor local para usar {APP_NAME} en el navegador")
    args = parser.parse_args()
    if not args.server:
        return desktop()
    server = create_server(app, host="127.0.0.1", port=args.port, threads=4)
    url = f"http://127.0.0.1:{server.effective_port}/"
    if sys.stdout:
        print(url, flush=True)
    else:
        # Windowed .exe started with --server: there is no console to show the URL
        # or to stop it, so open the browser and exit once the tabs are gone.
        def monitor():
            while True:
                time.sleep(15)
                with LOCK:
                    # Allow suspended tabs to resume after the PC wakes up.
                    if time.monotonic() - last_seen > (43200 if documents else 90):
                        os._exit(0)
        threading.Thread(target=monitor, daemon=True).start()
        webbrowser.open(url + "?ejemplo=estructura&tema=" + saved_theme())
    server.run()


if __name__ == "__main__":
    main()
