// `style.css` is one file for the whole console, as its policy allows no other: a rule with a common
// name reaches every page. What a screen adds for itself begins with a name that is its own.
import { expect, it } from 'vitest'
import css from '../src/style.css?raw'

/** The part of the styles (its comment), and the folder of the screen that it is for. */
const OWN = { 'the first things of a tenant': 'today', 'the Scratch page': 'queries', 'the design space': 'designs', 'the pipelines': 'pipelines', initiatives: 'initiatives', 'the library': 'library', 'the calls of a page': 'calls', 'the projects': 'projects', 'the runtimes': 'runtimes', 'the notebooks': 'notebooks', 'the vault': 'vault', 'the inbox': 'inbox', 'the schedule': 'schedule', 'the day': 'today', 'the week': 'weekly', 'the trash': 'storage', 'the templates': 'templates', 'the review queue': 'review', 'the levels side by side': 'global' }
const pages = Object.entries(import.meta.glob<string>('../src/**/*.vue', { query: '?raw', import: 'default', eager: true }))

/** Every name in a `class` of the pages that are not in `folder`, also the ones it is made of. */
function elsewhere(folder: string): Set<string> {
  const said = pages.filter(([path]) => !path.includes(`/screens/${folder}/`)).flatMap(([, page]) => [...page.matchAll(/:?class="([^"]*)"/g)].map(([, names]) => names ?? ''))
  return new Set(said.flatMap((names) => names.match(/[a-z][\w-]*/gi) ?? []))
}
const selectorsOf = (part: string) => part.replace(/\/\*[\s\S]*?\*\//g, '').split('}').flatMap((rule) => {
  const selector = rule.split('{').at(-2)?.trim() ?? ''
  return selector && !selector.startsWith('@') ? selector.replace(/\((?:[^()]|\([^()]*\))*\)/g, '').split(',').map((one) => one.trim()) : []
})

it.each(Object.entries(OWN))('the styles of %s reach no other page', (name, folder) => {
  const part = css.split(`\n/* ${name} */\n`)[1]?.split(/\n\/\* [^\n]*\*\/\n/)[0] ?? ''
  const others = elsewhere(folder)
  const selectors = selectorsOf(part)
  expect(selectors.length).toBeGreaterThan(5)
  const isOwn = (selector: string) => (selector.match(/\.[a-z][\w-]*/gi) ?? []).some((one) => !one.startsWith('.is-') && !others.has(one.slice(1)))
  expect(selectors.filter((selector) => !isOwn(selector))).toEqual([])
})

it('a hidden field shows nothing, not even how long its text is, nor a button that shows it', () => {
  const of = (selector: string) => css.split(`\n${selector} {`)[1]?.split('}')[0] ?? ''
  const field = '.param input.no-ink'
  for (const one of ['color', 'caret-color', '-webkit-text-fill-color']) expect(of(field)).toMatch(new RegExp(`(^|;| )${one}: transparent;`))
  expect(of(field)).toContain('forced-color-adjust: none;') // high contrast gives it no colour either
  expect(of(`${field}::selection`)).toMatch(/background: transparent; color: transparent;/)
  expect(of(`${field}::-ms-reveal`)).toContain('display: none;')
})

it('what shows with the focus takes no place: a press takes the focus away, and what lies beside it must not move under the mouse', () => {
  const rules = [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, selector = '', body = '']) => ({ selectors: selector.split(',').map((one) => one.trim()), body }))
  const shown = rules.filter(({ body }) => /display: (?!none)/.test(body)).flatMap(({ selectors }) => selectors.flatMap((one) => /:focus-(?:visible|within)\)? (\.[\w-]+)$/.exec(one)?.[1] ?? []))
  expect(shown).toEqual(['.focused', '.in-row', '.tip'])
  const apart = (name: string) => rules.some(({ selectors, body }) => selectors.some((one) => one === name || one === `.button ${name}`) && body.includes('position: absolute'))
  expect(shown.filter((name) => !apart(name))).toEqual([])
})

it('the choices of a filter go on in a second line where they have no room, and none breaks inside its words', () => {
  expect(css).toMatch(/\n\.choices\.chips \{[^}]*flex-wrap: wrap;/)
})

it('a log is laid out as a whole while a line of it is found: a part that is not drawn has no height, so there is no place to go to', () => {
  expect(css).toMatch(/\n\.log pre \{[^}]*content-visibility: auto; \}/)
  expect(css).toMatch(/\n\.log:has\(\.log-hit\) pre \{ content-visibility: visible; \}/)
})

it('the row that has the focus is marked, stops clear of what stays in sight over it, and shows the keys of its buttons', () => {
  const rules = [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, selector = '', body = '']) => ({ selector: selector.trim(), body }))
  const of = (property: string, ...parts: string[]) => rules.filter(({ selector, body }) => parts.every((part) => selector.includes(part)) && new RegExp(`(^|;|\\s)${property}:`).test(body))
  expect(of('background', 'tr[data-row]', ':focus-visible', ':has(:focus-visible)').map(({ body }) => body.trim())).toEqual(['background: var(--tint);'])
  expect(of('background', '[data-row]:not(tr)', ':focus-visible')).toHaveLength(1)
  const room = of('scroll-margin', '[data-row]', 'input[type=search]')
  expect(room.map(({ body }) => ['--over', '--filters', '--thead'].every((one) => body.includes(one)))).toEqual([true])
  expect(rules.filter(({ selector, body }) => selector.endsWith('.beside-page') && body.includes('--over: '))).toHaveLength(1) // the head of a side is its own
  expect(of('display', '[data-row]:has(:focus-visible) .in-row')).toHaveLength(1)
  for (const pane of ['main [data-row]', '.beside-page:has(']) expect(of('overflow-anchor', pane), 'or the browser scrolls as well as rows.ts').toHaveLength(1)
})

it('nothing makes the page wider than the window: no long name in the header, no long word in a text, no hidden name in the head of a table that scrolls', () => {
  // seen in Edge: each of the three gave the whole page a bar to scroll sideways with
  expect(css).toMatch(/\nbody \{[^}]*overflow-wrap: break-word;/)
  expect(css).toMatch(/\n\.button\.level \{[^}]*overflow-wrap: anywhere;/)
  // the header is one line: a name is cut off in it, and the row of levels is not there when it has no room
  for (const one of [/\n\.running \{[^}]*min-width: 0;/, /\n\.running > :last-child \{ overflow: hidden; text-overflow: ellipsis; \}/, /\n\.one-level \{ max-width: min\(210px, 36vw\); \}/, /\n\.one-level > \.level-name \{ overflow: hidden; text-overflow: ellipsis;/, /\nheader > \.segments\.unseen \{[^}]*height: 0;[^}]*overflow: hidden;/]) expect(css).toMatch(one)
  // `.hidden` is laid out from the nearest box with a position: the box that scrolls has none, as what a button in it opens reaches over its edge
  expect(css).toMatch(/\n:where\(\.scroll\) th:has\(> \.hidden\) \{ position: relative; \}/) // and one that stays has one by that
  expect(css).not.toMatch(/\n\.scroll \{[^}]*position:/)
  // the column of a narrow page doesn't wrap: each of its boxes would be as wide as it likes, and a table widen the page
  const wrapping = [...css.matchAll(/\n@container ([^{]*)\{([\s\S]*?)\n\}/g)].filter(([, , body = '']) => /\.with-aside[^{]*\{ flex-wrap: wrap/.test(body))
  expect(wrapping.map(([, when = '']) => when.trim())).toEqual(['(min-width: 761px) and (max-width: 1000px)'])
  expect(css).toMatch(/\n\.empty \{[^}]*overflow-wrap: anywhere;/)
})

it('the menu stays while the page scrolls, as high as the window, and no list of links that a page has does', () => {
  expect(css).toMatch(/\n\.side-menu \{ position: sticky; top: 0;[^}]*height: 100vh;/)
  for (const [, body = ''] of css.matchAll(/\nnav\b[^{]*\{([^}]*)\}/g)) expect(body).not.toMatch(/position|height/)
})

it('what goes by the room of a page goes by its own width, not by the window’s, which a menu and a page beside take from', () => {
  // those in a box over the page go by the window, and so does what is not the page's
  const byWindow = [...css.matchAll(/\n@media \(max-width: [\d.]+px\) \{([\s\S]*?\})\s*\}/g)].map(([, body = '']) => /[.\w-]+(?= [{>])/.exec(body)?.[0])
  expect(byWindow).toEqual(['header', '.new-pipeline-two', '.panes', '.vault-fields', '.event-line'])
  expect(css).toMatch(/\n\.panes > \* \{[^}]*container-type: inline-size;/)
})
