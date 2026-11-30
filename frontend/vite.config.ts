import { defineConfig, type PreviewServer, type ViteDevServer } from 'vite';
import react from '@vitejs/plugin-react';

const frontendCacheHeaders = {
  'Cache-Control': 'no-store, no-cache, must-revalidate',
  Pragma: 'no-cache',
  Expires: '0',
};

function applyFrontendCacheHeaders(server: ViteDevServer | PreviewServer) {
  server.middlewares.use((req, res, next) => {
    const path = req.url?.split('?', 1)[0] ?? '/';
    if (path !== '/api' && !path.startsWith('/api/')) {
      // Vite can return a 304 before applying server.headers. Set these early
      // so previously cached responses also receive the updated cache policy.
      for (const [name, value] of Object.entries(frontendCacheHeaders)) {
        res.setHeader(name, value);
      }
    }
    next();
  });
}

// IMPORTANT: the dev server (`npm run dev`) serves raw source files and the
// full import.meta.env object - never run it in production. For production,
// build with `npm run build` and serve the static `dist/` folder behind a
// web server / reverse proxy (see docker/nginx.conf).
export default defineConfig({
  plugins: [
    react(),
    {
      name: 'frontend-cache-control',
      configureServer: applyFrontendCacheHeaders,
      configurePreviewServer: applyFrontendCacheHeaders,
    },
  ],
  server: {
    host: '127.0.0.1',
    port: 8082,
    // Override Vite's per-resource defaults for HTML, JS, CSS, and public files.
    headers: frontendCacheHeaders,
    // Keep the frontend on the port used by the deployment's reverse proxy.
    strictPort: true,
    allowedHosts: ['regalyticshub.ubl.com.pk'],
    watch: {
      // Copies through a shared path may not emit filesystem change events.
      usePolling: true,
      interval: 500,
    },
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        secure: false,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
  preview: {
    headers: frontendCacheHeaders,
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    // Do NOT ship source maps to production: they expose original source code
    // and internal file paths (part of the Information Disclosure finding).
    sourcemap: false,
  },
});
