import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: the Flask API runs on :8200 (app/backend: flask --app app run -p 8200)
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5273,
    proxy: { '/api': process.env.COD_API_TARGET || 'http://127.0.0.1:8200' },
  },
})
