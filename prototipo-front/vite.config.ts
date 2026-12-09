import { defineConfig } from 'vite'
import react, { reactCompilerPreset } from '@vitejs/plugin-react'
import babel from '@rolldown/plugin-babel'

const apiTarget = process.env.VITE_API_TARGET || 'https://acessibus.org/api'
const wsTarget = process.env.VITE_WS_TARGET || 'wss://acessibus.org'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    babel({ presets: [reactCompilerPreset()] })
  ],
  server: {
    host: true,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
        secure: false,
        rewrite: (path) => path.replace(/^\/api/, '')
      },
      '/backoffice': {
        target: apiTarget.replace(/\/api\/?$/, ''),
        changeOrigin: true,
        secure: false
      },
      '/ws': {
        target: wsTarget,
        secure: false,
        ws: true
      }
    }
  }
})
