"""Genera src/oscuro.css (modo oscuro de Arco y Flecha) a partir de los CSS originales de Pliego.

Los CSS de Pliego no se tocan: por cada regla que fija un color se escribe una regla gemela
precedida de :root[data-theme='dark'] con el color convertido. Así, al traer una versión nueva
del repositorio original basta con volver a ejecutar:

    python marca/generar_tema_oscuro.py

La hoja del PDF (página, miniaturas, vista de estructura) conserva sus colores reales: en esas
reglas solo se adaptan contornos y sombras de la interfaz, nunca el fondo ni el texto.
"""
from pathlib import Path
import math
import re

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ["style.css", "studio.css", "structure.css"]
OUT = ROOT / "src" / "oscuro.css"
DARK = ":root[data-theme='dark']"

# Selectores que pintan el contenido del PDF: su fondo y su texto no cambian.
PAGE = re.compile(r"\.(sheetFrame|paper|raster|thumb|structSheet|object|mirror|highlight|handle|edge|dragShape)\b")
PAGE_SAFE_PROPS = {"outline", "outline-color", "box-shadow"}
TEXT_PROPS = {"color", "caret-color", "fill", "stroke", "-webkit-text-fill-color", "text-decoration-color"}
# Se copian también las longitudes de los atajos (border, outline, background) para que la
# regla gemela no pise una más específica del original que solo cambia, p. ej., border-width.
COLOR_PROPS = re.compile(r"^(color|caret-color|fill|stroke|-webkit-text-fill-color|text-decoration(-color)?|"
                         r"background[\w-]*|border(?!-radius)[\w-]*|outline[\w-]*|box-shadow|text-shadow|"
                         r"accent-color|column-rule[\w-]*|--[\w-]+)$")
# Variables de :root que son colores de texto o de acento.
TEXT_VARS = {"--muted", "--ink"}
ACCENT_VARS = {"--blue"}

NAMED = {"white": "#ffffff", "black": "#000000"}
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)|\b(?:white|black)\b")


# ---------- color ----------
def parse(token):
    token = NAMED.get(token.lower(), token)
    if token.startswith("#"):
        h = token[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
        return r, g, b, a
    nums = [x.strip() for x in re.split(r"[,\s/]+", token[token.index("(") + 1:-1]) if x.strip()]
    rgb = [float(v[:-1]) * 2.55 if v.endswith("%") else float(v) for v in nums[:3]]
    a = nums[3] if len(nums) > 3 else "1"
    a = float(a[:-1]) / 100 if a.endswith("%") else float(a)
    return rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, a


def to_lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def from_lin(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def oklch(r, g, b):
    r, g, b = map(to_lin, (r, g, b))
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    L = 0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s
    A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    return L, math.hypot(A, B), math.atan2(B, A)


def rgb(L, C, H):
    A, B = C * math.cos(H), C * math.sin(H)
    l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3
    m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3
    s = (L - 0.0894841775 * A - 1.2914855480 * B) ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def in_gamut(L, C, H):
    """Reduce la saturación hasta que el color quepa en sRGB."""
    for _ in range(40):
        lin = rgb(L, C, H)
        if all(-1e-4 <= c <= 1.0001 for c in lin):
            break
        C *= 0.92
    return tuple(min(1, max(0, from_lin(min(1, max(0, c))))) for c in rgb(L, C, H))


def fmt(r, g, b, a):
    out = "#" + "".join(f"{round(c * 255):02x}" for c in (r, g, b))
    return out + (f"{round(a * 255):02x}" if a < 0.999 else "")


def convert(token, kind):
    """kind: 'text', 'accent' o 'surface' (fondos, bordes, contornos, sombras)."""
    r, g, b, a = parse(token)
    L, C, H = oklch(r, g, b)
    if kind == "accent":
        return fmt(*in_gamut(min(0.72, L + 0.07), C, H), a)
    # Velos y tintes translúcidos funcionan sobre ambos fondos, salvo los muy claros.
    if a < 0.9 and not (L > 0.85 and a >= 0.3):
        return token
    if kind == "text":
        if L >= 0.62:          # texto claro sobre botones de color: se queda igual
            return token
        return fmt(*in_gamut(1.0 - 0.45 * L, C * 0.9, H), a)
    if L < 0.6:                # fondos oscuros o de acento: se quedan igual
        return token
    if C < 0.01:               # grises: un matiz azul muy leve, como el acento de la marca
        C, H = 0.0105, math.radians(262)
    return fmt(*in_gamut(0.205 + (1 - L) * 0.78, C * 0.9, H), a)


# ---------- CSS ----------
def strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def blocks(css):
    """Devuelve [(prelude, body)] del nivel actual."""
    out, i, n = [], 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        prelude, depth, k = css[i:j].strip(), 1, j + 1
        while depth and k < n:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        out.append((prelude, css[j + 1:k - 1]))
        i = k
    return out


def declarations(body):
    parts, depth, cur = [], 0, ""
    for ch in body:
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if ch == ";" and not depth:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    for p in parts:
        if ":" in p:
            prop, value = p.split(":", 1)
            yield prop.strip(), value.strip()


def scoped(selector):
    selector = selector.strip()
    if selector.startswith(":root"):
        return DARK + selector[5:]
    if re.match(r"html\b", selector):
        return DARK + selector[4:]
    return f"{DARK} {selector}"


def rule(prelude, body):
    selectors = [s.strip() for s in prelude.split(",")]
    ui = [s for s in selectors if not PAGE.search(s)]
    page = [s for s in selectors if PAGE.search(s)]
    out = []
    for group, page_rule in ((ui, False), (page, True)):
        if not group:
            continue
        decls = []
        for prop, value in declarations(body):
            if not COLOR_PROPS.match(prop) or (page_rule and prop not in PAGE_SAFE_PROPS):
                continue
            if prop.startswith("--") and not COLOR.search(value):
                continue
            kind = ("accent" if prop in ACCENT_VARS else
                    "text" if prop in TEXT_PROPS or prop in TEXT_VARS else "surface")
            decls.append(f"  {prop}: {COLOR.sub(lambda m: convert(m.group(0), kind), value)};")
        # Las reglas sin color también se copian para no alterar la cascada original.
        if decls:
            out.append(",\n".join(scoped(s) for s in group) + " {\n" + "\n".join(decls) + "\n}")
    return out


def walk(css):
    out = []
    for prelude, body in blocks(css):
        if prelude.startswith("@media") or prelude.startswith("@supports"):
            inner = walk(body)
            if inner:
                out.append(prelude + " {\n" + "\n".join("  " + l for l in "\n".join(inner).splitlines()) + "\n}")
        elif prelude.startswith("@"):
            continue           # @keyframes, @font-face: sin colores de interfaz
        else:
            out.extend(rule(prelude, body))
    return out


def main():
    parts = [
        "/* Generado por marca/generar_tema_oscuro.py: no editar a mano. */",
        f"{DARK} {{\n  color-scheme: dark;\n}}",
    ]
    for name in SOURCES:
        parts.append(f"/* ---- {name} ---- */")
        parts.extend(walk(strip_comments((ROOT / "src" / name).read_text(encoding="utf-8"))))
    # El PDF conserva sus colores reales: el texto sin color propio hereda el original.
    parts.append(
        f"{DARK} .sheetFrame,\n{DARK} .thumb,\n{DARK} .structSheet {{\n"
        "  color-scheme: light;\n  color: #1c2639;\n}"
    )
    OUT.write_text("\n".join(parts) + "\n", encoding="utf-8", newline="\n")
    print(f"{OUT.relative_to(ROOT)}: {len(parts)} reglas")


if __name__ == "__main__":
    main()
