import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import vue from '@vitejs/plugin-vue'
import type { Plugin } from 'vite'
import { defineConfig } from 'vitest/config'
import { ByTime } from './shards.ts'

const LICENCES = 'licences.md'

/** The packages in a worker, by their folders: it is built apart from the page, whose licence file
 * knows nothing of them. */
const inWorkers = new Set<string>()
const packagesOfWorkers = (): Plugin => ({
  name: 'packages-of-workers',
  generateBundle(_options, bundle) {
    for (const file of Object.values(bundle)) {
      for (const id of file.type === 'chunk' ? file.moduleIds : []) {
        const [folder] = /^.*\/node_modules\/(?:@[^/]+\/)?[^/]+/.exec(id.replaceAll('\\', '/')) ?? []
        if (folder) inWorkers.add(folder)
      }
    }
  },
})
/** Their notices, after those of the page, and what they say themselves of code they took over. */
const licencesOfWorkers = (): Plugin => ({
  name: 'licences-of-workers',
  enforce: 'post',
  generateBundle: {
    order: 'post',
    handler(_options, bundle) {
      const file = bundle[LICENCES]
      if (file?.type !== 'asset') throw new Error(`the build wrote no ${LICENCES}`)
      const read = (folder: string, name: string) => (existsSync(join(folder, name)) ? readFileSync(join(folder, name), 'utf-8').replaceAll('\r\n', '\n').trim() : '')
      const texts = [...inWorkers].sort().map((folder) => {
        const { name, version, license } = JSON.parse(read(folder, 'package.json')) as Record<string, string>
        const notice = read(folder, 'LICENSE')
        if (!notice) throw new Error(`${name} has no LICENSE`)
        return [`## ${name} - ${version} (${license})`, notice, read(folder, 'THIRD_PARTY_NOTICES')].filter(Boolean).join('\n\n')
      })
      file.source = `${[String(file.source).trimEnd(), ...texts].join('\n\n')}\n`
    },
  },
})

// The built page is committed: toft serves it from src/toft/console/web, and the owner needs
// no Node. CI builds it again and compares, so the build must come out the same everywhere.
export default defineConfig({
  plugins: [vue(), licencesOfWorkers()],
  worker: { plugins: () => [packagesOfWorkers()] },
  build: {
    outDir: '../src/toft/console/web',
    emptyOutDir: true,
    // no inline script: the page's Content-Security-Policy refuses one
    modulePreload: { polyfill: false },
    assetsInlineLimit: 0,
    reportCompressedSize: false,
    // the first of each with `light-dark(…)`, spring 2024: for older ones the build writes it out as two
    // variables, whose value is one of the two only, and `lightOf` (src/colours.ts) needs the light one
    cssTarget: ['chrome123', 'edge123', 'firefox120', 'safari17.5'],
    // the notices of the packages in it, which their licences ask for in every copy
    license: { fileName: LICENCES },
  },
  // a test gets the text of a stylesheet that it asks for (`?raw`), and an empty one of any other
  test: {
    environment: 'happy-dom', include: ['tests/**/*.test.ts'], setupFiles: ['tests/setup.ts'], restoreMocks: true, css: { include: /\.css\?raw$/ }, sequence: { sequencer: ByTime },
    // Only for a test that hangs. It goes by the computer's own clock, not the page's: the usual 5 s are over
    // for a test that opens every screen while the computer has much else to do.
    testTimeout: 60_000,
  },
})
