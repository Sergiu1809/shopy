// Where the API lives (A4): VITE_API_URL, else the local api. The socket URL is derived.
export const API_URL: string = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(/\/+$/, '')

export const WS_URL: string = `${API_URL.replace(/^http/, 'ws')}/ws/assistant`
