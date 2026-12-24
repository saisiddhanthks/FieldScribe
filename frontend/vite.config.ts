import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const phone = !!process.env.VITE_PHONE

export default defineConfig({
  base: phone ? './' : '/',
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8000' } },
  build: { outDir: phone ? 'dist-phone' : 'dist', chunkSizeWarningLimit: 1500 },
})
