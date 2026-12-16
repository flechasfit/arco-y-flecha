"""Empaqueta un ejecutable autónomo después de generar la interfaz."""
from pathlib import Path
import subprocess
import sys
import pymupdf as fitz
from PIL import Image

root = Path(__file__).resolve().parent
icon = root / "build" / "pliego.ico"
icon.parent.mkdir(exist_ok=True)
with fitz.open("src/mark.svg") as mark:
    page = mark[0]
    raster = page.get_pixmap(matrix=fitz.Matrix(256 / page.rect.width, 256 / page.rect.height), alpha=True)
    Image.frombytes("RGBA", (raster.width, raster.height), raster.samples).save(icon, format="ICO",
        sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])

# Edición Arco y Flecha: datos que muestra Windows en Propiedades > Detalles.
PRODUCT, COMPANY, VERSION, EXE = "Arco y Flecha", "FLECHAS AUTOMATE", (1, 0, 0, 0), "ArcoYFlecha"
short = ".".join(map(str, VERSION[:3]))
version_file = root / "build" / "version_info.txt"
version_file.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={VERSION}, prodvers={VERSION}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('0C0A04B0', [
      StringStruct('CompanyName', '{COMPANY}'),
      StringStruct('FileDescription', '{PRODUCT}'),
      StringStruct('FileVersion', '{short}'),
      StringStruct('InternalName', '{EXE}'),
      StringStruct('LegalCopyright', '© 2026 {COMPANY}. Basado en Pliego © 2026 jceronch1 (MIT).'),
      StringStruct('OriginalFilename', '{EXE}.exe'),
      StringStruct('ProductName', '{PRODUCT}'),
      StringStruct('ProductVersion', '{short}')])]),
    VarFileInfo([VarStruct('Translation', [0x0C0A, 1200])])
  ]
)
""", encoding="utf-8")

subprocess.run([
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--onefile",
    "--name", EXE, "--icon", str(icon), "--version-file", str(version_file), "--specpath", "build",
    "--collect-submodules", "fontTools.ttLib.tables",
    # Ventana nativa: pywebview carga su backend WebView2 (WinForms + pythonnet) en tiempo de ejecución.
    "--collect-all", "webview",
    "--hidden-import", "webview.platforms.winforms",
    "--hidden-import", "webview.platforms.edgechromium",
    "--hidden-import", "clr", "--collect-all", "pythonnet", "--collect-all", "clr_loader",
    "--add-data", f"{root / 'web'};web",
    "--add-data", f"{root / 'assets' / 'demo.pdf'};assets",
    "--add-data", f"{root / 'assets' / 'estructura.pdf'};assets",
    "--add-data", f"{root / 'assets' / 'ocr'};assets/ocr",
    "--collect-all", "pymupdf", "--collect-data", "docx", "--log-level", "WARN", str(root / "app.py")
], check=True, cwd=root)
