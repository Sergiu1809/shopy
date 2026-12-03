/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
// /api proxies to the api container so a tunnel serves web and api on one origin
// (Safari sends the strict refresh cookie only to the same site).
export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    allowedHosts: ['.trycloudflare.com', '.lhr.life', '.localhost.run'],
    proxy: {
      '/api': {
        target: 'http://api:8000',
        ws: true,
        changeOrigin: false,
        rewrite: (p) => p.replace(/^\/api/, ''),
        cookiePathRewrite: { '/auth': '/api/auth' },
      },
    },
  },
  test: { environment: 'jsdom' },
})
