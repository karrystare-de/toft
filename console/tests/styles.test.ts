// `style.css` is one file for the whole console, as its policy allows no other: a rule with a common
// name reaches every page. What a screen adds for itself begins with a name that is its own.
import { expect, it } from 'vitest'
import css from '../src/style.css?raw'

/** The part of the styles (its comment), and the folder of the screen that it is for. */
const OWN = { 'the design space': 'designs', 'the pipelines': 'pipelines' }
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
