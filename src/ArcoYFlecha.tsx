// Piezas propias de la edición Arco y Flecha: botón de tema, firma y ventana "Acerca de".
import { useEffect } from 'react'
import { Download, ExternalLink, Monitor, Moon, Sun, X } from 'lucide-react'
import mit from '../LICENSE?raw'
import logo from './mark.svg'
import { APP_NAME, APP_VERSION, COMPANY, SOURCE_URL } from './marca'
import { setTheme, useTheme } from './tema'
import './arcoyflecha.css'

export function ThemeButton() {
  const { theme } = useTheme()
  const next = theme === 'dark' ? 'light' : 'dark'
  const label = next === 'dark' ? 'Cambiar a modo oscuro' : 'Cambiar a modo claro'
  return (
    <button className="outline themeToggle" title={label} aria-label={label} onClick={() => setTheme(next)}>
      {theme === 'dark' ? <Sun /> : <Moon />}
    </button>
  )
}

export function Signature({ onClick }: { onClick: () => void }) {
  return (
    <button className="firma" title={'Acerca de ' + APP_NAME} onClick={onClick}>
      by {COMPANY}
    </button>
  )
}

const thirdParty: [string, string, string][] = [
  ['PyMuPDF / MuPDF', 'Artifex Software', 'AGPL-3.0'],
  ['Datos de OCR (tessdata_fast)', 'Proyecto Tesseract OCR', 'Apache 2.0'],
]
const others =
  'pywebview (BSD-3), Flask (BSD-3), Waitress (ZPL 2.1), Pillow (MIT-CMU), pikepdf (MPL-2.0), ' +
  'OpenCV (Apache 2.0), NumPy (BSD-3), python-docx (MIT), openpyxl (MIT), fontTools (MIT), ' +
  'pythonnet (MIT), React (MIT), Lucide (ISC), Inter (OFL 1.1).'

export function About({ close }: { close: () => void }) {
  const { manual } = useTheme()
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        close()
      }
    }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [close])
  return (
    <div
      className="shade"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) close()
      }}
    >
      <div className="dialog about" role="dialog" aria-modal="true" aria-label={'Acerca de ' + APP_NAME}>
        <div className="dialogTitle">
          Acerca de
          <button title="Cerrar" onClick={close}>
            <X />
          </button>
        </div>
        <div className="aboutHead">
          <img src={logo} alt="" />
          <div>
            <strong>{APP_NAME}</strong>
            <span>Versión {APP_VERSION}</span>
          </div>
        </div>
        <p className="aboutBy">
          Desarrollado por <b>{COMPANY}</b>
        </p>
        <p className="aboutCredit">Basado en Pliego de jceronch1 (licencia MIT)</p>
        <h3>Licencias de terceros</h3>
        <ul className="aboutLicenses">
          {thirdParty.map(([name, owner, license]) => (
            <li key={name}>
              <span>
                {name}
                <small>{owner}</small>
              </span>
              <b>{license}</b>
            </li>
          ))}
        </ul>
        <p className="aboutOthers">Otros componentes: {others}</p>
        <details className="aboutMit">
          <summary>Licencia MIT de Pliego</summary>
          <pre>{mit.replace(/\r/g, '').trim().replace(/(?<!\n)\n(?!\n)/g, ' ')}</pre>
        </details>
        <div className="buttons">
          {manual && (
            <button className="outline" title="Volver a seguir el tema de Windows" onClick={() => setTheme(null)}>
              <Monitor />
              Usar tema de Windows
            </button>
          )}
          <a className="aboutSource" href={SOURCE_URL} target="_blank" rel="noreferrer">
            <ExternalLink />
            Código fuente
          </a>
          <button className="primary" onClick={close}>
            Cerrar
          </button>
        </div>
      </div>
    </div>
  )
}

// Aviso al cerrar la ventana de escritorio con cambios sin exportar.
export function CloseDialog({
  name,
  exportAndClose,
  discard,
  cancel,
}: {
  name: string
  exportAndClose: () => void
  discard: () => void
  cancel: () => void
}) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation()
        cancel()
      }
    }
    window.addEventListener('keydown', key, true)
    return () => window.removeEventListener('keydown', key, true)
  }, [cancel])
  return (
    <div
      className="shade closeAsk"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) cancel()
      }}
    >
      <div className="dialog" role="alertdialog" aria-modal="true" aria-label="Cambios sin exportar">
        <div className="dialogTitle">
          Cambios sin exportar
          <button title="Cancelar" onClick={cancel}>
            <X />
          </button>
        </div>
        <p>
          <b>{name}</b> tiene cambios que aún no se han exportado. Si cierras {APP_NAME} sin exportar, se
          perderán.
        </p>
        <div className="buttons">
          <button className="outline" onClick={cancel}>
            Cancelar
          </button>
          <button className="outline danger" onClick={discard}>
            Cerrar sin guardar
          </button>
          <button className="primary" autoFocus onClick={exportAndClose}>
            <Download />
            Exportar y cerrar
          </button>
        </div>
      </div>
    </div>
  )
}
