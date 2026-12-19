import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { existsSync, readFileSync } from 'node:fs'
import { parseEnv } from 'node:util'

export default defineConfig(() => {
  const file = new URL('../.env.local', import.meta.url)
  const local = existsSync(file) ? parseEnv(readFileSync(file, 'utf8')) : {}
  const port = Number(process.env.KG_PORT ?? local.KG_PORT ?? '5050')
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Invalid KG_PORT')
  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: { '/api': 'http://127.0.0.1:' + port },
    },
  }
})
