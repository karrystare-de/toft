// What can be read, and told apart. A box that is light has dark text wherever it is put: the list of
// warnings is shown on a page and in the notice, whose own text is white. And the levels' colours, in
// both looks, as `style.css` has them.
import { afterEach, describe, expect, it } from 'vitest'
import { type App, createApp, h } from 'vue'
import css from '../src/style.css?raw'
import { COLOURS, iconOf, TONES } from '../src/tones'
import { level } from './page'
import KeyButton from '../src/components/KeyButton.vue'
import WarningList from '../src/components/WarningList.vue'

let app: App | undefined
const style = document.createElement('style')
afterEach(() => { app?.unmount(); document.body.replaceChildren(); style.remove() })

const channel = (part: number) => (part / 255 <= 0.03928 ? part / 255 / 12.92 : ((part / 255 + 0.055) / 1.055) ** 2.4)
function brightness(colour: string): number {
  const hex = colour.replace(/^#(.)(.)(.)$/, '#$1$1$2$2$3$3')
  if (!/^#[0-9a-f]{6}$/i.test(hex)) throw new Error(`no colour that is known here: ${colour}`)
  const [red, green, blue] = [1, 3, 5].map((at) => channel(parseInt(hex.slice(at, at + 2), 16))) as [number, number, number]
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue
}
/** The background that is behind an element's text: its own, or that of what it is in. */
function behind(el: Element): string {
  const own = getComputedStyle(el).backgroundColor || getComputedStyle(el).background
  return own && own !== 'none' && own !== 'transparent' ? own : el.parentElement ? behind(el.parentElement) : '#fff'
}
function between(one: string, other: string): number {
  const [light, dark] = [brightness(one), brightness(other)].sort((a, b) => b - a) as [number, number]
  return (light + 0.05) / (dark + 0.05)
}
const contrast = (el: Element): number => between(getComputedStyle(el).color, behind(el))

it.each(['page', 'notice', 'notice failed', 'form-box', 'palette', 'confirm'])('every word of a warning can be read in a box of the class %s', (where) => {
  style.textContent = css
  document.head.append(style)
  const box = document.body.appendChild(document.createElement('div'))
  const warnings = [{ code: 'TITLE_TAKEN', message: 'why', hint: 'so' }]
  app = createApp(() => h('div', { class: where }, ['Added ', h('span', { class: where.startsWith('notice') ? 'notice-hint' : 'muted' }, 'so'), h(WarningList, { warnings })]))
  app.mount(box)
  expect(box.querySelectorAll('.warnings *').length).toBeGreaterThan(3)
  const poor = [...box.querySelectorAll('*')].filter((el) => contrast(el) < 4.5)
  expect(poor.map((el) => `${el.className || el.tagName} ${contrast(el).toFixed(1)}`)).toEqual([])
})

it.each(['page', 'card', 'notice', 'notice failed'])('a button that looks like a link can be read in a box of the class %s', (where) => {
  // happy-dom gives a variable no value, so it is written where it is used
  style.textContent = css.replace(/var\((--accent)\)/g, (_, name: string) => new RegExp(`${name}: (#\\w+);`).exec(css)?.[1] ?? '')
  document.head.append(style)
  const box = document.body.appendChild(document.createElement('div'))
  app = createApp(() => h('div', { class: where }, h(KeyButton, { alike: true, look: 'link' }, () => 'The rows that break it are below')))
  app.mount(box)
  expect(contrast(box.querySelector('button') as Element)).toBeGreaterThan(4.5)
})

describe('the colours of the levels', () => {
  const LOOKS = ['light', 'dark'] as const
  type Look = (typeof LOOKS)[number]
  const rule = (selector: string) => css.split(`\n${selector} {`)[1]?.split('}')[0] ?? ''
  /** What `text` gives in each look: `light-dark(#fff, #17181b)`. */
  const inBoth = (text: string): Record<Look, string> => {
    const [, light = '', dark = ''] = /light-dark\((#\w+), (#\w+)\)/.exec(text) ?? []
    return { light, dark }
  }
  const all = [...css.matchAll(/^\.tone-(\w+) \{ --tone: (light-dark[^;]+); \}$/gm)].map(([, name = '', given = '']) => ({ name, ...inBoth(given) }))
  const onIt = inBoth(rule(':is(.level-square, .colour-show)'))
  const inRoot = (name: string) => new RegExp(`--${name}: (#\\w+);`).exec(rule(':root'))?.[1] ?? ''
  const hovered = /tbody tr:hover > \* \{ background: (#\w+); \}/.exec(css)?.[1] ?? ''
  /** What a level's name stands on: the paper of a table and of the header, the switcher, the page, and a
   * row under the mouse. The dark ones are the design's: no page has them yet. */
  const GROUNDS: Record<Look, string[]> = { light: [...['white', 'side', 'ground'].map(inRoot), hovered], dark: ['#1f2125', '#101114', '#17181b'] }
  const eight = all.filter(({ name }) => COLOURS.includes(name))

  // -- how far apart two are for an eye: OKLab, for who sees red, or green, not at all (Machado and others, 2009)
  type Triple = [number, number, number]
  const times = (rows: number[][], [x, y, z]: Triple) => rows.map(([a = 0, b = 0, c = 0]) => a * x + b * y + c * z) as Triple
  const EYES = {
    'every kind': [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    'no red': [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    'no green': [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
  }
  const CONES = [[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566], [0.0883024619, 0.2817188376, 0.6299787005]]
  const LAB = [[0.2104542553, 0.793617785, -0.0040720468], [1.9779984951, -2.428592205, 0.4505937099], [0.0259040371, 0.7827717662, -0.808675766]]
  function seen(colour: string, eye: number[][]): Triple {
    const lit = [1, 3, 5].map((at) => channel(parseInt(colour.slice(at, at + 2), 16))) as Triple
    const there = times(eye, lit).map((part) => Math.min(1, Math.max(0, part))) as Triple
    return times(LAB, times(CONES, there).map(Math.cbrt) as Triple)
  }
  const apart = (one: string, other: string, eye: number[][]) => {
    const [a, b] = [seen(one, eye), seen(other, eye)]
    return 100 * Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])
  }

  it('are the eight of a tenant, personal’s and Global’s, and the tab’s icon has the light ones', () => {
    expect(all.map(({ name }) => name)).toEqual([...COLOURS, 'personal', 'global'])
    expect(Object.fromEntries(eight.map(({ name, light }) => [name, light]))).toEqual(TONES)
    const fill = (of: Parameters<typeof iconOf>[0]) => /fill="(#\w+)"/.exec(decodeURIComponent(iconOf(of)))?.[1]
    expect([fill(level('personal', 1, null)), fill(null)]).toEqual(all.slice(-2).map(({ light }) => light))
    expect(css.match(/--tone:/g)).toHaveLength(all.length + 1) // and no other rule gives one: `.tone-none` takes it
  })
  it('stay where the system has its own colours, as they are what they say', () => {
    expect(rule(':is(.level-square, .colour-show)')).toContain('forced-color-adjust: none;')
    expect(rule('.level-square.tone-global')).toContain('forced-color-adjust: auto;') // a ring, in the system's
  })
  it.each(LOOKS)('are read in the %s look: the number on each, and each as a name on what it stands on', (look) => {
    expect([...GROUNDS[look], onIt[look]].filter((one) => !/^#\w{3,6}$/.test(one))).toEqual([])
    const poor = all.flatMap((one) => [
      ...(one.name === 'global' ? [] : [[one.name, 'its number', between(one[look], onIt[look])] as const]),
      ...GROUNDS[look].map((ground) => [one.name, ground, between(one[look], ground)] as const),
    ]).filter(([, , found]) => found < 4.5)
    expect(poor).toEqual([])
  })
  it.each(LOOKS)('differ in the %s look, also for eyes that see red and green alike', (look) => {
    const some = all.filter(({ name }) => name !== 'global') // which is grey, with no ground of its own
    const near = Object.entries(EYES).flatMap(([eye, how]) => some.flatMap((one, at) => some.slice(at + 1).map((other) =>
      [eye, one.name, other.name, apart(one[look], other[look], how)] as const)))
    expect(near).toHaveLength(3 * 36) // each with each, nine of them
    expect(near.filter(([, , , found]) => found < 6)).toEqual([]) // side by side, an eye tells 2 apart
  })
})
