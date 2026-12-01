// Theme choice (GH-56): System follows prefers-color-scheme; Light or Dark is saved in
// localStorage and set as data-theme on <html> (index.html applies it before first paint).
export type Theme = 'system' | 'light' | 'dark'

const KEY = 'shopy.theme'
const BAR = { light: '#ffffff', dark: '#000000' }

export function getTheme(): Theme {
  try {
    const saved = localStorage.getItem(KEY)
    return saved === 'light' || saved === 'dark' ? saved : 'system'
  } catch {
    return 'system'
  }
}

export function setTheme(theme: Theme): void {
  try {
    if (theme === 'system') localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, theme)
  } catch {
    // Private mode: the choice lasts for this page only.
  }
  const root = document.documentElement
  if (theme === 'system') root.removeAttribute('data-theme')
  else root.setAttribute('data-theme', theme)
  // The status bar colour follows a manual choice; System keeps the per-scheme meta tags.
  document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach((m) => {
    const scheme = m.media.includes('dark') ? 'dark' : 'light'
    m.content = theme === 'system' ? BAR[scheme] : BAR[theme]
  })
}
