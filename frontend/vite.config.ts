import { sveltekit } from '@sveltejs/kit/vite';
import { SvelteKitPWA } from '@vite-pwa/sveltekit';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [
    sveltekit(),
    SvelteKitPWA({
      registerType: 'autoUpdate',
      strategies: 'generateSW',
      manifest: {
        name: 'Personal Kanban',
        short_name: 'Kanban',
        description: 'Offline-first personal Kanban project manager',
        display: 'standalone',
        background_color: '#0f172a',
        theme_color: '#0f172a',
        start_url: '/',
        scope: '/',
        icons: [
          { src: '/icons/icon-192.png', sizes: '192x192', type: 'image/png' },
          { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png' },
          { src: '/icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' }
        ]
      },
      workbox: {
        // Cache the app shell so the PWA launches offline. The data layer
        // (IndexedDB) and the /sync API are intentionally NOT cached here.
        globPatterns: ['**/*.{js,css,html,svg,png,ico,woff,woff2}'],
        navigateFallback: '/',
        navigateFallbackDenylist: [/^\/api/, /^\/sync/, /^\/auth/]
      },
      devOptions: { enabled: false }
    })
  ],
  server: {
    port: 5173,
    host: true,
    // In dev, proxy API routes to the local FastAPI backend so the client can
    // stay same-origin (matches the Caddy production setup, no CORS needed).
    proxy: {
      '/auth': 'http://localhost:8000',
      '/sync': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
      '/api': 'http://localhost:8000',
      // Phase 2 multi-user endpoints (admin user mgmt, user directory, sharing).
      '/admin': 'http://localhost:8000',
      '/users': 'http://localhost:8000',
      '/projects': 'http://localhost:8000'
    }
  }
});
