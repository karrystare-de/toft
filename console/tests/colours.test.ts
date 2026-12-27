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
/** A place that takes a colour, and what is given there: `color: red`, `fill="red"`, `backgroundColor: 'red'`,
 * `strokeStyle = 'red'`. */
const TAKES = /(?<![\w-])(?:[\w-]*color|background(?:-?image)?|fill(?:Style)?|stroke(?:Style)?|border(?:-?\w+)*|outline|(?:box|text)-?shadow|caret|filter|mask(?:-?image)?|list-?style|text-?decoration|--[\w-]+)['"]?\s*[:=]\s*(['"`]?)([^;'"`\n]*)/gi
/** The same where a script gives it, and may choose: `stroke: isBad ? 'red' : 'green'`, `:fill="…"`. */
const CHOSEN = /(?<![\w-])(?:[\w-]*color|background(?:Image)?|fill(?:Style)?|stroke(?:Style)?|border\w*|outline|(?:box|text)Shadow|filter)['"]?\s*(?::|=(?!=)"?)\s*([^;,{}\n]*\?[^;,{}\n]*)/gi
const STRING = /(['`])(.*?)\1/g
const WORD = new RegExp(`(?<![\\w$.#-])(?:${WORDS})(?![\\w(.-])`, 'gi')

/** `text` without its comments, on the same lines. */
const bareOf = (text: string) => text.replace(/\/\*[\s\S]*?\*\/|<!--[\s\S]*?-->/g, (one) => one.replace(/[^\n]/g, ' ')).replace(/(^|\s)\/\/.*/gm, '$1')
/** Each colour that is written out in `text`, with its line. */
function writtenOut(name: string, text: string): string[] {
  const bare = bareOf(text)
  const line = (at: number) => bare.slice(0, at).split('\n').length
  const found = [...bare.matchAll(WRITTEN)].map((one) => [one.index, one[0]] as const)
  for (const place of bare.matchAll(TAKES)) {
    const given = place[2] ?? ''
    const inStyle = /style="[^"]*$/.test(bare.slice(0, place.index)) // an attribute of a page
    const isStyle = name.endsWith('.css') || inStyle || place[1] || place[0].includes('=')
    if (isStyle) for (const word of given.matchAll(WORD)) found.push([place.index + place[0].length - given.length + word.index, word[0]])
  }
  for (const place of bare.matchAll(CHOSEN)) {
    const given = place[1] ?? ''
    const from = place.index + place[0].length - given.length
    for (const text of given.matchAll(STRING)) for (const word of (text[2] ?? '').matchAll(WORD)) found.push([from + text.index + 1 + word.index, word[0]])
  }
  // in a sheet each value counts, whatever takes it, but for what gives names of its own
  const sheets = name.endsWith('.css') ? [[0, bare] as const] : [...bare.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((one) => [one.index + one[0].indexOf('>') + 1, one[1] ?? ''] as const)
  for (const [from, sheet] of sheets) for (const value of sheet.matchAll(/(?<=[{;]\s*)(?!(?:animation|grid|font|transition|content|will-change|container|view-)[\w-]*:)[\w-]+:([^;{}]*)(?=[;}])/g)) {
    const given = value[1] ?? ''
    for (const word of given.matchAll(WORD)) found.push([from + value.index + value[0].length - given.length + word.index, word[0]])
  }
  return [...new Map(found.map((one) => [one[0], one])).values()].sort(([a], [b]) => a - b).map(([at, said]) => `${name}:${line(at)} ${said}`)
}

describe('a colour that is written out', () => {
  it.each([
    ['a.css', '.a { color: #fff; }', '#fff'], ['a.css', '.a {\n  border: 1px solid #C9D5F5;\n}', '#C9D5F5'],
    ['a.css', '.a { box-shadow: 0 1px 2px rgb(0 0 0 / .2); }', 'rgb(0 0 0 / .2)'], ['a.css', '.a { fill: hsl(1 2% 3%); }', 'hsl(1 2% 3%)'],
    ['a.css', '.a { background: linear-gradient(white 0 2px, var(--soft) 2px); }', 'white'], ['a.css', '.a { --of: tomato; }', 'tomato'],
    ['a.vue', '<path fill="#fff" />', '#fff'], ['a.vue', '<path stroke="red" />', 'red'], ['a.vue', '<b style="color: gray" />', 'gray'],
    ['a.ts', "const look = { '.a': { backgroundColor: 'white' } }", 'white'], ['a.ts', "pen.strokeStyle = 'rgb(1 2 3)'", 'rgb(1 2 3)'],
    ['a.ts', "const INK = '#1d1f22' // the text", '#1d1f22'], ['a.ts', "pen.strokeStyle = 'white'", 'white'], ['a.ts', "pen.fillStyle = on ? 'var(--x)' : 'red'", 'red'],
    ['a.css', '.a { background-image: linear-gradient(white, var(--soft)); }', 'white'], ['a.css', '.a { text-decoration: underline red; }', 'red'],
    ['a.css', '.a { filter: drop-shadow(0 1px 2px black); }', 'black'], ['a.css', '.a { mask: url(#x); scrollbar-color: var(--ink) gray }', 'gray'],
    ['a.ts', "const look = { '.a': { backgroundImage: 'linear-gradient(white, var(--soft))' } }", 'white'], ['a.vue', '<style scoped>\n.a { list-style: disc red; }\n</style>', 'red'],
    ['a.vue', '<path :style="{ stroke: isBad ? \'red\' : \'var(--good)\' }" />', 'red'], ['a.vue', '<path :fill="on ? \'var(--ink)\' : \'blue\'" />', 'blue'],
    ['a.vue', '<path :style="{ width: size, stroke: `green` }" />', 'green'],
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
    ['a.ts', "const own = { background: red }"], ['a.css', '.red { animation: gold 1s; grid-area: tan; font-family: Snow, serif; }'], ['a.css', 'a:hover > .white { margin: 0 }'],
    ['a.vue', '<path :style="{ stroke: isBad ? \'var(--bad)\' : \'none\', title: \'red\' }" />'], ['a.vue', '<b :title="fill ? \'red\' : \'blue\'" />'],
    ['a.ts', "fill(row, 'red'); const has = { fill: true, name: 'red' }"],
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

/** The names that stand as a text of their own, as a canvas is told of one: `'--kind-blue'`. */
const stringsOf = (text: string): string[] => [...bareOf(text).matchAll(/(['"`])(--[a-z][\w-]*)\1/g)].map(([, , name = '']) => name)
/** Where such a text is an option of a command instead: `--title`. */
const OF_COMMANDS = ['src/screens/library/command.ts', 'src/screens/schedule/command.ts', 'src/screens/schedule/ImportBox.vue', 'src/screens/pipelines/given.ts']

/** The names that a rule, a page or a script gives itself: `--of: …`, `{ '--tone': … }`, `setProperty('--tone', …)`. */
const ownOf = (text: string): string[] => [...bareOf(text).matchAll(/(?<![\w(-])(--[\w-]+)['"`]?:|setProperty\(\s*['"`](--[\w-]+)/g)].map(([, given, set]) => given ?? set ?? '')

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
    const given = new Set([...names, ...sources.flatMap(([, text]) => ownOf(text))])
    const missing = sources.flatMap(([file, text]) => [...text.matchAll(/var\((--[\w-]+)\)/g)].filter(([, name = '']) => !given.has(name)).map(([, name]) => `${file} ${name}`))
    expect(missing).toEqual([])
    const asked = sources.filter(([file]) => /\.(ts|vue)$/.test(file) && !OF_COMMANDS.includes(file)).flatMap(([file, text]) => stringsOf(text).filter((name) => !given.has(name)).map((name) => `${file} ${name}`))
    expect(asked).toEqual([])
  })
  it('are seen as a text too, as a canvas is told of one', () => {
    expect(stringsOf("valueOf('--nobody'), { idea: '--kind-rde' }, `--of`, `--tone-${colour}`, 'a -- b', '--', '--help'")).toEqual(['--nobody', '--kind-rde', '--of', '--help'])
    expect(ownOf(".a { --of: red } { '--tone': x } style.setProperty('--at', y); [on ? '--one' : '--two', '--three'], var(--four, red), { idea: '--five', }")).toEqual(['--of', '--tone', '--at'])
  })
})
