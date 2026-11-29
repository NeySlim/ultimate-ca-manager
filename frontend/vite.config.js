import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'
import fs from 'fs'
import bundleModules from './scripts/bundle-modules.js'

// Single source of truth: VERSION at repo root
const appVersion = fs.readFileSync(path.resolve(__dirname, '../VERSION'), 'utf-8').trim()

// The SSR build (scripts/prerender-guide.js) draws the guide at build time: it ships nothing,
// so it does not record bundle-modules.json
export default defineConfig(({ isSsrBuild }) => ({
  // bundle-modules.json: the modules fused into dist/, read by scripts/ci/sbom.py
  // Tailwind leaves minifying and syntax lowering to Vite (build.target), as the 3.x PostCSS plugin did;
  // its colour fallbacks for color-mix() come from the compiler itself
  plugins: isSsrBuild ? [react(), tailwindcss({ optimize: false })] : [react(), tailwindcss({ optimize: false }), bundleModules({ root: __dirname, file: path.resolve(__dirname, 'bundle-modules.json') })],
  // Per checkout: node_modules may be a link shared by several checkouts
  cacheDir: path.resolve(__dirname, '.vite'),
  define: {
    __APP_VERSION__: JSON.stringify(appVersion),
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'https://localhost:8443',
        changeOrigin: true,
        secure: false,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    // No manual chunk groups: under Rolldown they move the entry's shared modules into extra chunks
    // and split its stylesheet in an order that changes the cascade.
    // The browsers Vite 7 built for: Vite 8 raised its default, which would drop Safari 16.0 to 16.3
    target: ['chrome107', 'edge107', 'firefox104', 'safari16'],
    rolldownOptions: {
      treeshake: {
        // These barrels hold only `export … from`: what the entry does not import is dropped.
        // src/i18n/index.js runs code on import and must never be listed.
        moduleSideEffects: [
          { test: /[\\/]src[\\/](services|hooks|contexts|components(?:[\\/](help|overview|atelier|work))?)[\\/]index\.js$/, sideEffects: false },
        ],
      },
    },
  },
}))
