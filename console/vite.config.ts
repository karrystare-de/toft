import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

// The built page is committed: toft serves it from src/toft/console/web, and the owner needs
// no Node. CI builds it again and compares, so the build must come out the same everywhere.
export default defineConfig({
  plugins: [vue()],
  build: {
    outDir: '../src/toft/console/web',
    emptyOutDir: true,
    // no inline script: the page's Content-Security-Policy refuses one
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
    reportCompressedSize: false,
    // the notices of the packages in it, which their licences ask for in every copy
    license: { fileName: 'licences.md' },
  },
  test: { environment: 'happy-dom', include: ['tests/**/*.test.ts'], restoreMocks: true },
})
