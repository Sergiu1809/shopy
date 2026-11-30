// A tiny history router (no dependency): the current path and a navigate function.
import { useCallback, useEffect, useState } from 'react'

export function useRoute(): [string, (path: string, replace?: boolean) => void] {
  const [path, setPath] = useState(() => window.location.pathname)
  useEffect(() => {
    const onPop = () => setPath(window.location.pathname)
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  const navigate = useCallback((to: string, replace = false) => {
    if (to !== window.location.pathname) {
      if (replace) window.history.replaceState(null, '', to)
      else window.history.pushState(null, '', to)
    }
    setPath(to)
  }, [])
  return [path, navigate]
}
