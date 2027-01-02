// Every way in which the page asks an address for something. A page that stayed open while its
// console stopped may have anybody at that address, so each way has something that stands before it
// (`src/recognise.ts`), and is in one of the two lists here with it. One that is in none fails: let
// it go through `get` and `post` of `src/api.ts`, or give it its proof, and then say so here.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

/** What may ask: a call, or an element with an address. */
const WAYS = {
  'fetch(': /(?<![.\w])(?:window\.|globalThis\.|self\.)?fetch\((?![^()]*\)\s*\{)/g, // no method of that name
  XMLHttpRequest: /\bnew XMLHttpRequest\b/g,
  'new Worker': /\bnew (?:Shared)?Worker\b/g,
  EventSource: /\bnew EventSource\b/g,
  WebSocket: /\bnew WebSocket\b/g,
  BroadcastChannel: /\bnew BroadcastChannel\b/g,
  sendBeacon: /\bsendBeacon\b/g,
  serviceWorker: /\bserviceWorker\b/g,
  'import(': /(?<!typeof )(?<![.\w])import\(/g,
  FontFace: /\bnew FontFace\b/g,
  'a page that opens': /\bwindow\.open\(|\blocation\.(?:assign|replace|reload)\(|\blocation(?:\.href)? = /g,
  'src=': /\s:?(?:src|srcset|poster|data)=(?=["'])/g,
  '.src': /\.(?:src|srcset|srcdoc) = |\.innerHTML\b|\bv-html\b/g,
  'src:': /\b(?:src|srcset): (?!string)/g,
  '<iframe': /<(?:iframe|object|embed|video|audio|source|link|script src)[\s=]/g,
  'createElement': /createElement\('(?:a|iframe|img|link|script|object|embed|video|audio)'\)/g,
  _blank: /_blank/g,
  'new Image': /\bnew (?:Image|Audio)\b/g,
}
type Way = keyof typeof WAYS

/** The ways there are in the sources: what each is, how often, and why it may be. */
const SOURCES: [file: string, way: Way, times: number, why: string][] = [
  ['recognise.ts', 'fetch(', 1, 'the question itself: without the cookie, and with nothing typed'],
  ['api.ts', 'fetch(', 1, '`answerOf`, for `get` and `post`: `sure` first, and only an answer with a proof counts'],
  ['screens/library/sending.ts', 'XMLHttpRequest', 1, 'a file: `sure(true)` first, and only an answer with a proof counts'],
  ['diagrams/draw.ts', 'new Worker', 1, 'a proof before it, another before it is given a text, and it ends when the console is lost'],
  ['diagrams/render.ts', 'src:', 1, 'a `data:` address with all of the picture in it: nobody is asked'],
  ['editor/diagrams.ts', '.src', 1, 'that picture'],
  ['editor/diagrams.ts', 'createElement', 1, 'that picture'],
  ['components/ProvenFrame.vue', '<iframe', 1, '`useProven`: a proof before it, another after it, else it goes'],
  ['components/ProvenFrame.vue', 'src=', 1, '`useProven`'],
  ['screens/library/PreviewCard.vue', 'src=', 1, '`useProven`'],
  ['screens/library/PreviewCard.vue', '_blank', 1, 'a PDF in a tab of its own: the reader opens it, as a bookmark (the design says what that means)'],
  ['screens/library/DetailsCard.vue', '_blank', 1, 'where a file came from: another site, which gets nothing of the console’s'],
  ['screens/library/FilePage.vue', 'createElement', 1, 'a download: `beSure` before it is pressed'],
  ['screens/tools/zips.ts', 'createElement', 1, 'a download: `beSure` before it is pressed'],
  ['screens/schedule/changes.ts', 'a page that opens', 1, 'the web address of a meeting, for who presses Join: another site, which gets nothing of the console’s'],
  ['screens/schedule/changes.ts', '_blank', 1, 'that tab'],
  ['tones.ts', 'createElement', 1, 'the tab’s icon: a `data:` address, so nobody is asked'],
  ['othertabs.ts', 'BroadcastChannel', 1, 'to any tab at this address, a stranger’s too: it says nothing, and one that hears it asks `/api/start` with `get`'],
  ['screens/documents/embedded.ts', 'createElement', 1, 'a picture in a text: `onceSure` before it has an address'],
  ['screens/documents/embedded.ts', '.src', 1, 'that picture'],
  ['screens/documents/printing.ts', 'createElement', 1, 'a picture on paper: `onceSure` before it has an address, or a diagram, whose `data:` address has all of it'],
  ['screens/documents/printing.ts', 'src:', 1, 'that picture of the library'],
]
/** What proves the console in the file of such a way. */
const PROOFS: Record<string, RegExp> = {
  'screens/library/sending.ts': /const first = sure\(true\)/,
  'diagrams/draw.ts': /onceProven\(mine, \(\) => \{[^}]*new Worker/,
  'components/ProvenFrame.vue': /useProven\([^]*v-if="at"[^>]*:src="at"/,
  'screens/library/PreviewCard.vue': /at: picture, came \} = useProven\([^]*<img v-if="picture" :src="picture"/,
  'screens/library/FilePage.vue': /await beSure\(\)\s+const link = document\.createElement\('a'\)/,
  'screens/tools/zips.ts': /if \(!await attempt\(beSure\)\) return\s+const link = document\.createElement\('a'\)/,
  'screens/documents/embedded.ts': /onceSure\(\)\.then\(\(\) => \{ picture\.src = /,
  'screens/documents/printing.ts': /await Promise\.race\(\[onceSure\(\), ended\(signal\)\]\)\s+if \(signal\.aborted\) return\s+await pictureIn\(place, \{ alt: name, src: /,
}
/** An `import(` loads the console's own code. These ask for a proof first, and there is no other. */
const LOADS = [/fromConsole\(\(\) => import\('[^']+'\)\)/g, /lazily\(async \(\) => \(await (?:import\('[^']+'\)|pages\(\))\)/g]
const PAGES = "const pages = () => import('./pages')\n" // of a screen, which `LOADS` awaits

const read = (folder: string, which: RegExp) => readdirSync(folder, { recursive: true, encoding: 'utf-8' })
  .filter((name) => which.test(name)).map((name) => [name.replaceAll('\\', '/'), readFileSync(join(folder, name), 'utf-8')] as const)
const found = (text: string) => (Object.keys(WAYS) as Way[]).map((way) => [way, text.match(WAYS[way])?.length ?? 0] as const).filter(([, times]) => times)

describe('in the sources', () => {
  const files = read(join(__dirname, '../src'), /\.(ts|vue|css)$/)
    .map(([name, text]) => [name, text.replace(/^\s*(\/\/|\*|\/\*).*$/gm, '').replace(/ \/\/ .*$/gm, '')] as const) // what is said about one is none
  it('are those of the list, each with what stands before it', () => {
    const all = files.flatMap(([name, text]) => found(text).filter(([way]) => way !== 'import(').map(([way, times]) => `${name}: ${way} ${times}`))
    expect(all.sort()).toEqual(SOURCES.map(([name, way, times]) => `${name}: ${way} ${times}`).sort())
    for (const [name, proof] of Object.entries(PROOFS)) expect([name, proof.test(files.find(([one]) => one === name)?.[1] ?? '')]).toEqual([name, true])
  })
  it('load the console’s own code only once it has proved itself', () => {
    const loads = files.filter(([, text]) => found(text).some(([way]) => way === 'import('))
    expect(loads.length).toBeGreaterThan(5)
    const rest = loads.map(([name, text]) => [name, LOADS.reduce((left, one) => left.replace(one, ''), text.replace(PAGES, ''))] as const)
    expect(rest.filter(([, text]) => /import\(|pages\(\)/.test(text.replace(/typeof import\(/g, ''))).map(([name]) => name)).toEqual([])
    expect(files.find(([name]) => name === 'lazy.ts')?.[1]).toContain('await fromConsole(load)')
  })
  it('have no style that asks for anything', () => {
    expect(files.filter(([name, text]) => name.endsWith('.css') && /url\(|@import/.test(text)).map(([name]) => name)).toEqual([])
  })
})

/** The page as it is built, which the console serves: what the packages in it do, too. */
const BUILT: [part: RegExp, way: Way, times: number, why: string][] = [
  [/^index-.*js$/, 'fetch(', 2, '`recognise.ts` and `api.ts`'],
  [/^index-.*js$/, 'import(', 20, '`lazily` and `fromConsole`, each with the parts and styles it needs, which come with it'],
  [/^index-.*js$/, 'BroadcastChannel', 1, '`othertabs.ts`'],
  [/^index-.*js$/, 'XMLHttpRequest', 1, '`library/sending.ts`, which quick capture is ready with'],
  [/^index-.*js$/, 'new Worker', 1, '`diagrams/draw.ts`, for the text and for the paper'],
  [/^editor-.*js$/, 'import(', 8, '`fromConsole`, each a language of `editor/code.ts`'],
  [/^draw-.*js$/, 'new Image', 1, 'Cytoscape draws a picture in a node, when its style names one: ours names none'],
]
describe('in the built page', () => {
  const assets = read(join(__dirname, '../../src/toft/console/web'), /\.(js|css|html)$/).map(([name, text]) => [name.replace('assets/', ''), text] as const)
  const js = assets.filter(([name]) => name.endsWith('.js') && name !== 'lab.js')
  /** Without the ways that are written otherwise there, which the sources' list has. */
  const asked = (text: string) => found(text).filter(([way]) => !['src=', '.src', 'src:', '<iframe', 'createElement', '_blank', 'a page that opens'].includes(way))
  it('are those of the sources, and what a package does by itself', () => {
    const all = js.flatMap(([name, text]) => asked(text).map(([way, times]) => `${name}: ${way} ${times}`))
    const known = BUILT.map(([part, way, times]) => `${js.find(([name]) => part.test(name))?.[0]}: ${way} ${times}`)
    expect(all.sort()).toEqual(known.sort())
  })
  it('the worker that draws diagrams has all it needs in its one file, and asks for nothing', () => {
    const [name, text] = js.find(([one]) => one.startsWith('worker-')) ?? ['', '']
    expect(name).not.toBe('')
    expect(text).not.toMatch(/importScripts|\bimport\.meta|^import\b|;import[{"'`]/)
    expect(asked(text)).toEqual([])
  })
  it('no style asks for anything, and the page itself for no more than its own files', () => {
    for (const [name, text] of assets.filter(([one]) => one.endsWith('.css'))) expect([name, /url\((?!#|"?data:)|@import/.test(text)]).toEqual([name, false])
    const page = assets.find(([name]) => name === 'index.html')?.[1] ?? ''
    expect([...page.matchAll(/(?:src|href)="([^"]*)"/g)].map(([, to]) => to?.replace(/-[\w-]+\./, '.')).sort()).toEqual(['/assets/index.css', '/assets/index.js', '/icon.svg'])
  })
})
