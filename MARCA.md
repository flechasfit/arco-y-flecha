# Arco y Flecha · FLECHAS AUTOMATE

Edición de marca de [Pliego](LICENSE) (MIT, © 2026 jceronch1). Versión 1.0.0.

Los módulos, archivos y variables internos conservan los nombres de Pliego (`X-Pliego`, `.pliego`,
`pliego.ico`…) para poder traer actualizaciones del repositorio original con pocos conflictos.

## Archivos propios

| Archivo | Qué hace |
| --- | --- |
| `src/marca.ts` | Nombre, versión, compañía y enlace **Código fuente** (`SOURCE_URL`: cambiarlo al publicar el repositorio). |
| `src/tema.ts` | Tema claro/oscuro: sigue a Windows hasta que se elige a mano; la elección se guarda en `%APPDATA%\Arco y Flecha\ajustes.json`. |
| `src/ArcoYFlecha.tsx`, `src/arcoyflecha.css` | Botón de tema, firma "by FLECHAS AUTOMATE" y ventana "Acerca de" con licencias. |
| `src/oscuro.css` | **Generado**: modo oscuro de la interfaz. La hoja del PDF conserva sus colores reales. |
| `marca/generar_tema_oscuro.py` | Genera `src/oscuro.css` a partir de `style.css`, `studio.css` y `structure.css` sin modificarlos. |

Cambios mínimos en archivos de Pliego: textos visibles en `src/main.tsx`, `index.html`, `app.py` y
`ai_engine.py`; tema y título de ventana en `app.py`; nombre y datos de versión del .exe en `build.py`.

## Traer una actualización de Pliego

```bash
git merge <rama-o-remoto-de-pliego>
python marca/generar_tema_oscuro.py   # rehace el modo oscuro con los CSS nuevos
npm run build
python build.py                        # genera dist\ArcoYFlecha.exe
```
