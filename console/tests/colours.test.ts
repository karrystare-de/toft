// Every colour has its name in `colours.css`, and stands written out nowhere else: so one name is one
// colour on every page, and a second look needs one file more and no page.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const NAMES = 'src/colours.css'
/** What can't take a name, and why. */
const APART: Record<string, string> = {
  'public/icon.svg': 'the browser fetches and draws it by itself, outside of any page: no style reaches it',
}
const ROOT = join(import.meta.dirname, '..')
const front = ['src', 'public'].flatMap((folder) =>
  readdirSync(join(ROOT, folder), { recursive: true, encoding: 'utf-8' }).map((name) => `${folder}/${name.replaceAll('\\', '/')}`))
  .filter((name) => /\.(css|ts|vue|js|svg|html)$/.test(name)).concat('index.html')
const read = (name: string) => readFileSync(join(ROOT, name), 'utf-8').replaceAll('\r\n', '\n')

// CSS's own names for colours. `transparent`, `currentcolor` and the system's (`Highlight`) are none:
// they say to have no colour of one's own.
const WORDS = 'aliceblue|antiquewhite|aqua(?:marine)?|azure|beige|bisque|black|blanchedalmond|blue(?:violet)?|brown|burlywood|cadetblue|chartreuse|chocolate|coral|cornflowerblue|cornsilk|crimson|cyan|dark\\w+|deep(?:pink|skyblue)|dimgr[ae]y|dodgerblue|firebrick|floralwhite|forestgreen|fuchsia|gainsboro|ghostwhite|gold(?:enrod)?|gr[ae]y|green(?:yellow)?|honeydew|hotpink|indianred|indigo|ivory|khaki|lavender(?:blush)?|lawngreen|lemonchiffon|light(?:blue|coral|cyan|gr[ae]y|green|pink|salmon|seagreen|skyblue|slategr[ae]y|steelblue|yellow|goldenrodyellow)|lime(?:green)?|linen|magenta|maroon|medium\\w+|midnightblue|mintcream|mistyrose|moccasin|navajowhite|navy|oldlace|olive(?:drab)?|orange(?:red)?|orchid|pale\\w+|papayawhip|peachpuff|peru|pink|plum|powderblue|purple|rebeccapurple|red|rosybrown|royalblue|saddlebrown|salmon|sandybrown|sea(?:green|shell)|sienna|silver|skyblue|slate(?:blue|gr[ae]y)|snow|springgreen|steelblue|tan|teal|thistle|tomato|turquoise|violet|wheat|white(?:smoke)?|yellow(?:green)?'
const WRITTEN = /#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])|\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^)]*\)/gi
/** A place that takes a colour, and what is given there: `color: red`, `fill="red"`, `backgroundColor: 'red'`. */
const TAKES = /(?<![\w-])(?:[\w-]*color|background|fill|stroke|border(?:-?\w+)*|outline|(?:box|text)-?shadow|caret|--[\w-]+)['"]?\s*[:=]\s*(['"`]?)([^;'"`\n]*)/gi
const WORD = new RegExp(`(?<![\\w$.#-])(?:${WORDS})(?![\\w(.-])`, 'gi')

/** Each colour that is written out in `text`, with its line. */
function writtenOut(name: string, text: string): string[] {
  // the comments are cut out, and not their lines
  const bare = text.replace(/\/\*[\s\S]*?\*\/|<!--[\s\S]*?-->/g, (one) => one.replace(/[^\n]/g, ' ')).replace(/(^|\s)\/\/.*/gm, '$1')
  const line = (at: number) => bare.slice(0, at).split('\n').length
  const found = [...bare.matchAll(WRITTEN)].map((one) => [one.index, one[0]] as const)
  for (const place of bare.matchAll(TAKES)) {
    const given = place[2] ?? ''
    const inStyle = /style="[^"]*$/.test(bare.slice(0, place.index)) // an attribute of a page
    const isStyle = name.endsWith('.css') || inStyle || place[1] || place[0].includes('=')
    if (isStyle) for (const word of given.matchAll(WORD)) found.push([place.index + place[0].length - given.length + word.index, word[0]])
  }
  return found.sort(([a], [b]) => a - b).map(([at, said]) => `${name}:${line(at)} ${said}`)
}

describe('a colour that is written out', () => {
  it.each([
    ['a.css', '.a { color: #fff; }', '#fff'], ['a.css', '.a {\n  border: 1px solid #C9D5F5;\n}', '#C9D5F5'],
    ['a.css', '.a { box-shadow: 0 1px 2px rgb(0 0 0 / .2); }', 'rgb(0 0 0 / .2)'], ['a.css', '.a { fill: hsl(1 2% 3%); }', 'hsl(1 2% 3%)'],
    ['a.css', '.a { background: linear-gradient(white 0 2px, var(--soft) 2px); }', 'white'], ['a.css', '.a { --of: tomato; }', 'tomato'],
    ['a.vue', '<path fill="#fff" />', '#fff'], ['a.vue', '<path stroke="red" />', 'red'], ['a.vue', '<b style="color: gray" />', 'gray'],
    ['a.ts', "const look = { '.a': { backgroundColor: 'white' } }", 'white'], ['a.ts', "pen.strokeStyle = 'rgb(1 2 3)'", 'rgb(1 2 3)'],
    ['a.ts', "const INK = '#1d1f22' // the text", '#1d1f22'],
  ])('is found in %s: %s', (name, text, said) => {
    expect(writtenOut(name, text).map((one) => one.replace(/^a\.\w+:\d+ /, ''))).toEqual([said])
  })
  it('is said with its line', () => {
    expect(writtenOut('a.css', '/* #fff\n #000 */\n.a { color: #fff; }')).toEqual(['a.css:3 #fff'])
  })
  it.each([
    ['a.css', '.a { color: var(--ink); background: transparent; border-color: Highlight; stroke: currentcolor; }'],
    ['a.css', '.tone-blue { --tone: var(--tone-blue); } .is-red-hot { color: inherit; }'], ['a.css', '#app { margin: 0; }'],
    ['a.vue', '<a href="#top" :style="{ color: `var(${name})` }">#12</a>'], ['a.ts', "const level = { colour: 'blue' } // red, #fff"],
    ['a.ts', "const own = { background: red }"],
  ])('is not seen in %s: %s', (name, text) => {
    expect(writtenOut(name, text)).toEqual([])
  })

  it(`stands in ${NAMES} alone`, () => {
    expect(front.length).toBeGreaterThan(300)
    expect(writtenOut(NAMES, read(NAMES)).length).toBeGreaterThan(80)
    const others = front.filter((name) => name !== NAMES && !(name in APART))
    expect(others.flatMap((name) => writtenOut(name, read(name))), 'take its name from colours.css, or give it one there').toEqual([])
  })
  it('is still in what is set apart', () => {
    expect(Object.keys(APART).filter((name) => !writtenOut(name, read(name)).length)).toEqual([])
  })
})

describe('the names of the colours', () => {
  const names = [...read(NAMES).matchAll(/^ {2}(--[\w-]+): /gm)].map(([, name = '']) => name)
  const sources = front.filter((name) => name !== NAMES).map((name) => [name, read(name)] as const)
  it('are each given once, and each is used', () => {
    expect(names.length).toBeGreaterThan(80)
    expect(names.filter((name, at) => names.indexOf(name) !== at)).toEqual([])
    const all = sources.map(([, text]) => text).join('\n')
    expect(names.filter((name) => !new RegExp(`${name}(?![\\w-])`).test(all))).toEqual([])
  })
  it('are there: a name that nobody gave is no colour at all', () => {
    // a rule or a page may give one of its own, as `--tone`; one with a value for when it isn't there may be missing
    const given = new Set([...names, ...sources.flatMap(([, text]) => [...text.matchAll(/(?<![\w(-])(--[\w-]+)['"]?(?::|,)/g)].map(([, name = '']) => name))])
    const missing = sources.flatMap(([file, text]) => [...text.matchAll(/var\((--[\w-]+)\)/g)].filter(([, name = '']) => !given.has(name)).map(([, name]) => `${file} ${name}`))
    expect(missing).toEqual([])
  })
})
