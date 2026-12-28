// What can be read, and told apart. A box that is light has dark text wherever it is put: the list of
// warnings is shown on a page and in the notice, whose own text is white. And the levels' colours, in
// both looks, as `colours.css` has them.
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it } from 'vitest'
import { type App, createApp, h } from 'vue'
import { openEditor } from '../src/editor/editor'
import editorLook from '../src/editor/look.ts?raw'
import sqlLook from '../src/editor/sql.ts?raw'
import css from '../src/style.css?raw'
import { COLOURS, iconOf } from '../src/tones'
import { giveNames, type Look, LOOKS, NAMES, stylesIn, valueIn, valuesOf } from './coloured'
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
/** What is seen of a colour that lets `opacity` of itself through: with that much of its ground. */
const faded = (colour: string, ground: string, opacity: number): string => `#${[1, 3, 5].map((at) => {
  const [own = 0, under = 0] = [colour, ground].map((one) => parseInt(one.replace(/^#(.)(.)(.)$/, '#$1$1$2$2$3$3').slice(at, at + 2), 16))
  return Math.round(own * opacity + under * (1 - opacity)).toString(16).padStart(2, '0')
}).join('')}`
function between(one: string, other: string): number {
  const [light, dark] = [brightness(one), brightness(other)].sort((a, b) => b - a) as [number, number]
  return (light + 0.05) / (dark + 0.05)
}
const contrast = (el: Element): number => between(getComputedStyle(el).color, behind(el))

const inEach = (boxes: string[]) => LOOKS.flatMap((look) => boxes.map((where) => [look, where] as const))
it.each(inEach(['page', 'notice', 'notice failed', 'form-box', 'palette', 'confirm']))('in the %s look every word of a warning can be read in a box of the class %s', (look, where) => {
  style.textContent = stylesIn(look)
  document.head.append(style)
  const box = document.body.appendChild(document.createElement('div'))
  const warnings = [{ code: 'TITLE_TAKEN', message: 'why', hint: 'so' }]
  app = createApp(() => h('div', { class: where }, ['Added ', h('span', { class: where.startsWith('notice') ? 'notice-hint' : 'muted' }, 'so'), h(WarningList, { warnings })]))
  app.mount(box)
  expect(box.querySelectorAll('.warnings *').length).toBeGreaterThan(3)
  const poor = [...box.querySelectorAll('*')].filter((el) => contrast(el) < 4.5)
  expect(poor.map((el) => `${el.className || el.tagName} ${contrast(el).toFixed(1)}`)).toEqual([])
})

it.each(inEach(['page', 'card', 'notice', 'notice failed']))('in the %s look a button that looks like a link can be read in a box of the class %s', (look, where) => {
  style.textContent = stylesIn(look)
  document.head.append(style)
  const box = document.body.appendChild(document.createElement('div'))
  app = createApp(() => h('div', { class: where }, h(KeyButton, { alike: true, look: 'link' }, () => 'The rows that break it are below')))
  app.mount(box)
  expect(contrast(box.querySelector('button') as Element)).toBeGreaterThan(4.5)
})

describe('the names of the colours', () => {
  type Rule = { of: string; gives: Record<string, string> }
  /** Each rule with the names it gives: `{ color: '--ink' }`; an edge of one side is `border-left`. */
  const inSheet = [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, of = '', body = '']) => ({ of: of.trim(), body }))
  const inEditor = [editorLook, sqlLook].flatMap((look) => [...look.matchAll(/^ {2}(?:'(.+?)'|\{ tag): (.*) \},$/gm)])
    .map(([all, of = all]) => ({ of, body: all.slice(all.indexOf('{ ') + 2).replace(/'?([\w-]+)'?: '([^']*)'/g, (_, name: string, said: string) => `${name.replace(/[A-Z]/g, (one) => `-${one.toLowerCase()}`)}: ${said};`) }))
  const rules: Rule[] = [...inSheet, ...inEditor].map(({ of, body }) => ({
    of, gives: Object.fromEntries([...body.matchAll(/(?<![\w-])([\w-]+): [^;]*?var\((--[\w-]+)\)/g)].filter(([, , name = '']) => NAMES.includes(name)).map(([, what = '', name = '']) => [what.replace(/^background-color$/, 'background').replace(/^(border(?:-\w+)?)-color$/, '$1'), name])),
  }))
  const given = (what: string) => [...new Set(rules.flatMap(({ gives }) => gives[what] ?? []))]
  const onDark = /^--(on-|log|notice)/ // text that stands on a dark ground in both looks, which its rule or the box around it gives
  /** What a text stands on that has no ground of its own: a page, a card, the head of a table, a row under the mouse. */
  const PLAIN = ['--ground', '--paper', '--soft', '--tint']
  const poor = (look: Look, pairs: (readonly [text: string, ground: string])[], least: number) =>
    [...new Set(pairs.map((pair) => pair.join(' on ')))].filter((pair) => {
      const [text = '', ground = ''] = pair.split(' on ')
      return between(valueIn(look, text), valueIn(look, ground)) < least
    })

  /** What is the same in both looks, and why. Each other name has a value of its own for the dark: one that
   * was forgotten is as bright there as in the light, or as dark. */
  const ALIKE: Record<string, string> = {
    '--on-fill': 'white on the blue and the red of a button, which are dark enough in both', '--on-notice': 'a notice is dark in both', '--on-notice-2': 'on it',
    '--notice-bad': 'its edge', '--on-log': 'a log is dark in both', '--log-note': 'on it', '--log-found': 'in it', '--pdf': 'round a PDF, which stays as it is',
    '--wash': 'half clear: it is as light as what it stands on',
  }
  it('have a value for each look, but for those that are the same in both', () => {
    const alike = NAMES.filter((name) => valuesOf(name).light === valuesOf(name).dark)
    expect(alike, 'give it a dark value too: `light-dark(#…, #…)`').toEqual(Object.keys(ALIKE).filter((name) => alike.includes(name)).sort((a, b) => NAMES.indexOf(a) - NAMES.indexOf(b)))
    expect(Object.keys(ALIKE).filter((name) => !alike.includes(name))).toEqual([])
  })
  it('are turned about in the dark: its grounds are dark, its text and its signs are light', () => {
    const lit = (look: Look, name: string) => brightness(valueIn(look, name))
    for (const ground of [...PLAIN, '--side', '--inset', '--hover', '--hover-side', '--picked']) expect([lit('light', ground) > 0.7, lit('dark', ground) < 0.06], ground).toEqual([true, true])
    for (const text of ['--ink', '--ink-2', '--muted', '--accent', '--bad', '--good-ink', '--warn-ink']) expect(lit('dark', text) > 0.3, text).toBe(true)
  })
  it('are found in the rules, those of the editor too', () => {
    expect(rules.find(({ of }) => of === '.is-failed')?.gives).toEqual({ background: '--bad-soft', color: '--bad' })
    expect(rules.find(({ of }) => of === '.cm-gutterElement.is-wrong')?.gives).toEqual({ background: '--bad-soft', color: '--bad' })
    expect(given('color').length).toBeGreaterThan(20)
    expect(given('background').length).toBeGreaterThan(35)
  })
  it('colour the hint in an empty field too, on a page and in an editor: a browser’s own grey is one for both looks', () => {
    for (const sheet of [inSheet, inEditor]) {
      const hint = sheet.find(({ of }) => ['::placeholder', '.cm-textfield::placeholder'].includes(of))
      expect(hint?.body).toMatch(/color: var\(--muted\);.* opacity: 1/)
    }
  })
  it.each(LOOKS)('can be read in the %s look: each text on the ground that its rule gives, else on each that a page has', (look) => {
    const pairs = rules.flatMap(({ gives: { color, background } }) => {
      if (!color || (onDark.test(color) && !background)) return []
      return background ? [[color, background] as const] : PLAIN.map((ground) => [color, ground] as const)
    })
    expect(pairs.length).toBeGreaterThan(300)
    expect(poor(look, pairs, 4.5)).toEqual([])
    const boxes = [['--on-notice', '--notice'], ['--on-notice-2', '--notice'], ['--notice-link', '--notice'], ['--on-ink-2', '--ink'], ['--on-fill', '--fill-bad-on'],
      ...['--log', '--log-found'].flatMap((ground) => ['--on-log', '--log-note', '--notice-link'].map((text) => [text, ground]))] as [string, string][]
    expect(poor(look, boxes, 4.5)).toEqual([])
  })
  it.each(LOOKS)('let the page’s own text be read on every ground of the %s look', (look) => {
    const signs = /^--(bar|sign$|good$|bad$|warn$|warn-ink$|dry$|accent$|muted$|fill|ink$|log|notice|pdf|line)/ // a dot, a bar, a line, or a ground with a text of its own
    const grounds = given('background').filter((name) => !signs.test(name) && valueIn(look, name).startsWith('#'))
    expect(grounds.length).toBeGreaterThan(20)
    const OWN: Record<string, string[]> = { '--found-now': ['--ink'], '--found-bad': ['--removed-ink'] } // a word, which has one colour
    const pairs = grounds.flatMap((ground) => (OWN[ground] ?? ['--ink', '--ink-2', '--muted', '--accent']).map((one) => [one, ground] as const))
    expect(poor(look, pairs, 4.5)).toEqual([])
  })
  it('light a word that was found in an editor in whatever it stands, a link or code with a ground of its own, and the one at the cursor otherwise', () => {
    const at = (selector: string) => rules.findIndex(({ of }) => of.split(', ').includes(selector))
    for (const [found, now] of [['.cm-lit', '.cm-lit-now'], ['.cm-searchMatch', '.cm-searchMatch-selected']] as const) {
      for (const its of [found, `${found} *`]) expect(rules[at(its)]?.gives.background, its).toBe('--found')
      for (const its of [now, `${now} *`]) expect(rules[at(its)]?.gives, its).toMatchObject({ background: '--found-now', color: '--ink' })
      expect([at('.cm-code-word') < at(`${found} *`), at(`${found} *`) < at(`${now} *`)]).toEqual([true, true]) // the later one is seen
    }
  })
  it.each(LOOKS)('let a word that was found be read in the %s look, in each colour that an editor gives a word', (look) => {
    const words = rules.slice(inSheet.length).flatMap(({ gives: { color, background } }) => (color && !background && !onDark.test(color) ? [color] : []))
    expect(new Set(words).size).toBeGreaterThan(7)
    expect(poor(look, words.map((one) => [one, '--found'] as const), 4.5)).toEqual([])
  })
  it.each(LOOKS)('can be read in the %s look where a rule lets the ground through (`opacity`)', (look) => {
    /** What fades for a moment, or can't be used while it does, and what is seen of it then. */
    const APART: Record<string, string> = {
      '.dry-run[inert]': 'while it is copied: nothing in it can be used', '.palette-pick.is-old': 'the answers to what was typed before, until the new ones come',
      '.stale': 'rows that are asked for again, until they come', '.entry-link.is-gone': 'the place that an entry is dragged from, until it is dropped',
      '.cm-diagram .is-old': 'a drawing, no text: the last one of a text that can’t be drawn now, as the words under it say',
    }
    const fading = [...inSheet, ...inEditor].flatMap(({ of, body }) => [...body.matchAll(/(?<![\w-])opacity: (0?\.\d+)/g)].map(([, much]) => [of, Number(much)] as const))
    expect(fading.map(([of]) => of)).toEqual(expect.arrayContaining(Object.keys(APART)))
    const poorly = fading.filter(([of]) => !(of in APART)).filter(([, much]) => PLAIN.some((ground) =>
      between(faded(valueIn(look, '--muted'), valueIn(look, ground), much), valueIn(look, ground)) < 4.5))
    expect(poorly).toEqual([])
    expect(faded('#000', '#ffffff', 0.4)).toBe('#999999')
  })
  it.each(LOOKS)('let a sign be seen in the %s look: a dot, the line of a diagram, the edge that says a state, what a graph is drawn in', (look) => {
    const states = ['--good', '--bad', '--warn', '--dry', '--accent', '--personal', '--sign']
    const kinds = NAMES.filter((name) => name.startsWith('--kind-'))
    const edges = rules.filter(({ gives }) => gives.background?.startsWith('--bar-')).map(({ gives }) => gives.border ?? '--line')
    expect(edges).toHaveLength(3) // the bars of a pipeline's runs, whose edge is what is seen
    const lines = rules.flatMap(({ gives }) => [gives.stroke, gives.fill, gives['border-left']]).filter((one): one is string => !!one && !/^--(line|on-ink|notice)/.test(one))
    expect(poor(look, [...states, ...kinds, ...edges, ...lines].flatMap((one) => PLAIN.map((ground) => [one, ground] as const)), 3)).toEqual([])
    expect(poor(look, [['--notice-bad', '--notice']], 3)).toEqual([])
    // the dot of a run on the chip that is picked, which is dark: with a ring, it stands on that
    const ring = rules.find(({ of }) => of === '.button.chip:is([aria-pressed=true], [aria-current=true]) .dot')?.gives.outline
    expect(poor(look, states.map((one) => [one, ring ?? '--ink'] as const), 3)).toEqual([])
    expect(poor(look, ring ? [[ring, '--ink']] : [], 3)).toEqual([])
  })
  it('stand apart from what they are on, in the dark about as far as in the light: a ground, an edge, a line that came, a word that was found', () => {
    /** On what one is seen that is not on a card. */
    const ON: Record<string, string> = { '--paper': '--ground', '--side': '--ground', '--hover-side': '--side', '--log-found': '--log', '--found-now': '--found', '--line-hover': '--line-strong' }
    const APART: Record<string, string> = { '--log': 'dark in both, and darker than a card that is dark too' }
    const names = [...new Set([...given('background'), ...given('border'), ...NAMES.filter((name) => /^--line|-line$/.test(name))])]
      .filter((name) => valueIn('dark', name).startsWith('#') && !/^--on-|-paper$/.test(name)) // a mark on a dark ground; a paper of its own, which its edge tells (`--bad-line`)
    expect(names).toEqual(expect.arrayContaining(['--picked', '--tint', '--added', '--removed', '--found', '--same', '--line', '--line-soft', '--line-strong', '--inset', '--hover']))
    const far = (look: Look, name: string) => between(valueIn(look, name), valueIn(look, ON[name] ?? '--paper')) - 1
    const near = names.filter((name) => far('light', name) < 0.04 || far('dark', name) < Math.min(0.6 * far('light', name), 0.5))
    expect(near).toEqual(Object.keys(APART))
    expect(far('dark', '--log')).toBeGreaterThan(0.15)
  })
  it.each(LOOKS)('dim the page under a dialog, and have a sheen of the card’s own colour round a name, in the %s look', (look) => {
    const clear = (name: string) => {
      const [, red, green, blue, much] = /^rgb\((\d+) (\d+) (\d+) \/ (\.\d+)\)$/.exec(valueIn(look, name)) ?? []
      return { colour: `#${[red, green, blue].map((one) => Number(one).toString(16).padStart(2, '0')).join('')}`, much: Number(much) }
    }
    const [veil, halo, ground, paper] = [clear('--veil'), clear('--halo'), valueIn(look, '--ground'), valueIn(look, '--paper')]
    expect(between(paper, faded(veil.colour, ground, veil.much))).toBeGreaterThan(between(paper, ground) + 0.05)
    expect(brightness(faded(veil.colour, ground, veil.much))).toBeLessThan(brightness(ground) * 0.75)
    expect([between(paper, halo.colour) < 1.05, halo.much > 0.8]).toEqual([true, true])
  })
  it.each(['markdown', 'sql'] as const)('stand over each colour that CodeMirror has by itself, which are for a light page: in an editor for %s', (language) => {
    /** What it colours that no editor here has, and why. */
    const APART: Record<string, string> = {
      '.cm-selectionBackground': 'the browser draws what is picked', '.cm-cursor': 'and the cursor, where a letter goes', '.cm-panels-bottom': 'the panel to find is at the top',
      '.cm-tooltip-section': 'one tip at a time', '.cm-tooltip-arrow': 'and without an arrow', '.cm-placeholder': 'none has a hint', '.cm-highlightSpace': 'none shows its spaces',
      '.cm-highlightTab': 'nor its tabs', '.cm-trailingSpace': 'nor those at an end',
    }
    const box = document.body.appendChild(document.createElement('div'))
    const editor = openEditor({ box, text: 'a', name: 'Text', language, readOnly: false, typed: () => undefined, untaken: () => undefined, follow: () => undefined })
    const view = EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement)
    // once more on the page, which has its sheets as a text
    const plain = new EditorView({ parent: document.body, extensions: view?.state.facet(EditorView.styleModule).map((one) => EditorView.styleModule.of(one)) })
    const all = [...document.querySelectorAll('style')].map(({ textContent }) => textContent).join('\n')
    const [, base = '', light = '', ...own] = [...view?.dom.classList ?? []]
    const parts = [...all.matchAll(/^(\.\S.*?) \{(.*)\}$/gm)].flatMap(([, of = '', body = '']) => of.split(', ').flatMap((one) =>
      [...body.matchAll(/([\w-]+): ([^;]*);/g)].map(([, what = '', said = '']) => ({ in: one.split(/[ .]/)[1] ?? '', of: one.replace(/^\.[^ .]+/, '').trim(), what, said }))))
    plain.destroy()
    editor.close()
    const has = (where: string, what: string) => parts.some((one) => own.includes(one.in) && `${what}-`.startsWith(`${one.what}-`) && [where, `.cm-panels${where}`].includes(one.of))
    const theirs = parts.filter((one) => [base, light].includes(one.in) && /#[\da-f]{3}|\b(rgba?\(|black|white|red|silver)/.test(one.said))
    expect(theirs.length).toBeGreaterThan(20)
    const bare = theirs.filter(({ of, what }) => !has(of, what) && !Object.keys(APART).some((one) => of.includes(one)))
    expect(bare.map(({ of, what, said }) => `${of} { ${what}: ${said} }`)).toEqual([])
  })
  it('what is drawn stands on a ground of its own where the computer sets the colours (forced colours): a picture, a diagram, a graph', () => {
    // the computer's ground may be black, and a picture that is drawn on nothing would be gone on it
    const grounds: Record<string, string> = { '.picture img': 'background: var(--paper);', '.graph': 'background: var(--paper);', '.cm-shows-picture img': 'background-color: var(--paper);', '.cm-diagram img': 'background-color: var(--drawing);' }
    for (const [of, ground] of Object.entries(grounds)) {
      const body = [...inSheet, ...inEditor].filter((one) => one.of === of).map((one) => one.body).join(' ')
      expect([of, body]).toEqual([of, expect.stringContaining('forced-color-adjust: none')])
      expect([of, `${body};`]).toEqual([of, expect.stringContaining(ground)])
      // and what was made for a white page has the light one in the dark look too
      expect([of, / color-scheme: light;/.test(` ${body}`)]).toEqual([of, of !== '.graph'])
    }
    // the dark drawing lies over the light one, which a press on it finds; on paper there is the light one alone
    expect(inEditor.find(({ of }) => of === '.cm-diagram .is-dark')?.body).toMatch(/color-scheme: dark;.* pointer-events: none/)
    expect(editorLook).toMatch(/\n {2}'@media print': \{ '\.cm-diagram \.is-dark': \{ display: 'none' \} \},\n/)
  })
})

describe('the colours of the levels', () => {
  const rule = (selector: string) => css.split(`\n${selector} {`)[1]?.split('}')[0] ?? ''
  const inBoth = (name: string): Record<Look, string> => ({ light: valueIn('light', name), dark: valueIn('dark', name) })
  const all = [...css.matchAll(/^\.tone-(\w+) \{ --tone: var\((--tone-\1)\); \}$/gm)].map(([, name = '', its = '']) => ({ name, ...inBoth(its) }))
  const onIt = inBoth('--on-tone')
  /** What a level's name stands on: the paper of a table and of the header, the switcher, the page, and a
   * row under the mouse. */
  const grounds = (look: Look) => ['--paper', '--side', '--ground', '--tint'].map((name) => valueIn(look, name))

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
    expect(rule(':is(.level-square, .colour-show)')).toContain('color: var(--on-tone);')
    expect(css).toContain('tbody tr:hover > * { background: var(--tint); }')
    const names = giveNames()
    const icon = (of: Parameters<typeof iconOf>[0]) => [...decodeURIComponent(iconOf(of)).matchAll(/fill="(#\w+)"/g)].map(([, one]) => one)
    const drawn = [...COLOURS.map((colour, at) => icon(level('acme', at + 2, colour))), icon(level('personal', 1, null)), icon(null)]
    names.remove()
    expect(drawn).toEqual(all.map(({ light }) => [light, onIt.light]))
    expect(css.match(/--tone:/g)).toHaveLength(all.length + 1) // and no other rule gives one: `.tone-none` takes it
  })
  it('have both looks in the built page as they stand here, so that the icon finds the light one in either', () => {
    const built = join(import.meta.dirname, '../../src/toft/console/web/assets')
    const [sheet = '', ...more] = readdirSync(built).filter((name) => /^index-.*\.css$/.test(name)).map((name) => readFileSync(join(built, name), 'utf-8'))
    expect(more).toEqual([])
    for (const { name, light, dark } of all) expect(sheet.replace(/#(.)\1(.)\2(.)\3\b/g, '#$1$2$3')).toContain(`--tone-${name}:light-dark(${light},${dark})`)
  })
  it('stay where the system has its own colours, as they are what they say', () => {
    expect(rule(':is(.level-square, .colour-show)')).toContain('forced-color-adjust: none;')
    expect(rule('.level-square.tone-global')).toContain('forced-color-adjust: auto;') // a ring, in the system's
  })
  it.each(LOOKS)('are read in the %s look: the number on each, and each as a name on what it stands on', (look) => {
    expect([...grounds(look), onIt[look]].filter((one) => !/^#\w{3,6}$/.test(one))).toEqual([])
    const poor = all.flatMap((one) => [
      ...(one.name === 'global' ? [] : [[one.name, 'its number', between(one[look], onIt[look])] as const]),
      ...grounds(look).map((ground) => [one.name, ground, between(one[look], ground)] as const),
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
