import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0', // Listen on all network interfaces
    port: 3000, // Use port 3000 for consistency
    strictPort: false, // Allow fallback to next available port if 3000 is taken
    allowedHosts: ['d1hwm54siqkb6u.cloudfront.net', 'localhost', '127.0.0.1', 'app.domain.com', 'dev.domain.com'],
    proxy: {
      '/api': {
        target: 'http://localhost:5000',
        changeOrigin: true,
        secure: false,
      },
    },
  },
  preview: {
    host: '0.0.0.0',
    port: 3000,
    allowedHosts: ['d1hwm54siqkb6u.cloudfront.net', 'localhost', '127.0.0.1', 'app.domain.com', 'dev.domain.com'],
    // Proxy API requests to backend to avoid mixed content issues
    proxy: {
      '/api': {
        target: 'http://localhost:5000',
        changeOrigin: true,
        secure: false,
      },
    },
  },
})
