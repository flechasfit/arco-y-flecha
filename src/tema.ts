// Tema claro/oscuro. Sin elección guardada sigue el tema de Windows; la elección manual
// se guarda en el equipo (la ventana de escritorio no conserva el almacenamiento del navegador).
import { useSyncExternalStore } from 'react'
import './oscuro.css'

export type Theme = 'light' | 'dark'
const KEY = 'arcoyflecha.tema'
const system = matchMedia('(prefers-color-scheme: dark)')
const valid = (t: unknown): t is Theme => t === 'light' || t === 'dark'

function initial(): Theme | null {
  // El programa de escritorio pasa la elección guardada en la URL para evitar un destello.
  const fromUrl = new URLSearchParams(location.search).get('tema')
  if (fromUrl === 'sistema') return null
  if (valid(fromUrl)) return fromUrl
  try {
    const stored = localStorage.getItem(KEY)
    return valid(stored) ? stored : null
  } catch {
    return null
  }
}

let chosen = initial()
const listeners = new Set<() => void>()
const current = (): Theme => chosen ?? (system.matches ? 'dark' : 'light')

function apply() {
  document.documentElement.dataset.theme = current()
  listeners.forEach((f) => f())
}
system.addEventListener('change', () => {
  if (!chosen) apply()
})
apply()

export function setTheme(theme: Theme | null) {
  chosen = theme
  try {
    if (theme) localStorage.setItem(KEY, theme)
    else localStorage.removeItem(KEY)
  } catch {
    /* almacenamiento no disponible */
  }
  fetch('/api/desktop/theme', {
    method: 'POST',
    headers: { 'X-Pliego': '1', 'Content-Type': 'application/json' },
    body: JSON.stringify({ theme: theme ?? 'sistema' }),
  }).catch(() => {})
  apply()
}

export function useTheme() {
  const theme = useSyncExternalStore(
    (f) => (listeners.add(f), () => listeners.delete(f)),
    current,
  )
  return { theme, manual: chosen !== null }
}
