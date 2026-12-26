// `style.css` is one file for the whole console, as its policy allows no other: a rule with a common
// name reaches every page. What a screen adds for itself begins with a name that is its own.
import { expect, it } from 'vitest'
import css from '../src/style.css?raw'

/** The part of the styles (its comment), and the folder of the screen that it is for. */
const OWN = { 'the design space': 'designs', 'the pipelines': 'pipelines', initiatives: 'initiatives', 'the library': 'library', 'the calls of a page': 'calls', 'the projects': 'projects', 'the runtimes': 'runtimes', 'the notebooks': 'notebooks', 'the vault': 'vault', 'the trash': 'storage' }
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
  expect(shown).toEqual(['.focused', '.tip'])
  const apart = (name: string) => rules.some(({ selectors, body }) => selectors.some((one) => one === name || one === `.button ${name}`) && body.includes('position: absolute'))
  expect(shown.filter((name) => !apart(name))).toEqual([])
})

it('a log is laid out as a whole while a line of it is found: a part that is not drawn has no height, so there is no place to go to', () => {
  expect(css).toMatch(/\n\.log pre \{[^}]*content-visibility: auto; \}/)
  expect(css).toMatch(/\n\.log:has\(\.log-hit\) pre \{ content-visibility: visible; \}/)
})
