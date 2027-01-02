// `style.css` is one file for the whole console, as its policy allows no other: a rule with a common
// name reaches every page. What a screen adds for itself begins with a name that is its own.
import { expect, it } from 'vitest'
import css from '../src/style.css?raw'

/** The part of the styles (its comment), and the folder of the screen that it is for. */
const OWN = { 'the zips of kits': 'tools', 'the first things of a tenant': 'today', 'the Scratch page': 'queries', 'the design space': 'designs', 'the pipelines': 'pipelines', initiatives: 'initiatives', 'the library': 'library', 'the calls of a page': 'calls', 'the projects': 'projects', 'the runtimes': 'runtimes', 'the notebooks': 'notebooks', 'the vault': 'vault', 'the inbox': 'inbox', 'the schedule': 'schedule', 'the day': 'today', 'the week': 'weekly', 'the trash': 'storage', 'the templates': 'templates', 'the review queue': 'review', 'the levels side by side': 'global' }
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

it('a word of 300 letters goes on in the next line of a row, and widens no page', () => {
  // seen in Edge: a lake's purpose, a file that a document uses, and the crumbs of a subtask did
  expect(css).toMatch(/\n:where\(\.row, \.crumbs\) > \* \{ overflow-wrap: anywhere; \}/)
})

/** Every rule: its selectors, what it says, and the room it is for. */
const RULES = (() => {
  const all: { when: string; selector: string; body: string }[] = []
  let when = ''
  for (const [, start, selector = '', body = ''] of css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/(?:\n(?=\S))?(?:\s*(@[^{}]+)\{|([^{}@]+)\{([^{}]*)\}|\s*\})/g)) {
    if (start) when = start.trim()
    else if (selector) all.push({ when, selector: selector.trim(), body })
    else when = ''
  }
  return all
})()

it('only what stands in a box that scrolls by itself forgets the header: all else would stop under it', () => {
  const forgets = RULES.filter(({ body }) => /--over: 0px/.test(body))
  const boxes = forgets.flatMap(({ when, selector }) => (/^:where\(main, \.beside-page\) :is\((.*)\) > \*$/.exec(selector)?.[1]?.split(', ') ?? [selector.replace(/ > \*$/, '')]).map((box) => ({ when, box })))
  expect(boxes.length).toBeGreaterThan(8)
  expect(forgets.filter(({ selector }) => !selector.endsWith(' > *'))).toEqual([]) // Tab may go to the box itself, which scrolls with the page
  for (const { when, box } of boxes.filter((one) => one.box !== 'dialog')) {
    const its = RULES.filter((rule) => rule.selector === box && (!rule.when || rule.when === when) && /overflow(-y)?: auto/.test(rule.body))
    expect(its.length, `${box} ${when}`).toBeGreaterThan(0)
  }
  expect(boxes.filter(({ box, when }) => /^aside/.test(box) && !when)).toEqual([]) // beside a wide list only its filters do
})
it('the bar for what is ticked stays at the foot of the window, and no row and nothing in one stops under it', () => {
  const of = (selector: string) => RULES.filter((rule) => rule.selector.startsWith(selector)).map(({ body }) => body).join()
  expect(of('.many-bar')).toMatch(/position: sticky; bottom: 0;/)
  expect(of(':where([data-row], main input[type=search])')).toContain('0 max(90px, var(--foot, 0px) + 12px);')
  expect(of(':where(main, .beside-page) :where(a[href], button, input')).toContain('scroll-margin-bottom: var(--foot, 0px);')
  expect(of('[data-foot] :is(a[href], button, input, select)')).toContain('scroll-margin: 0;')
  expect(RULES.filter(({ selector, body }) => selector.includes('many-bar') && /scroll-margin/.test(body))).toEqual([]) // it is measured (`foot.ts`)
})
it('what the arrows marked in a list to pick from is seen in the reader’s own colours too', () => {
  expect(RULES.find(({ when, selector }) => when.includes('forced-colors') && selector === '.palette-pick[aria-selected=true]')?.body).toContain('outline: 2px solid Highlight')
})
it('the day that shows, today, a day with a log and the heading that its reader is at are told apart in those too', () => {
  const [forced] = [RULES.filter(({ when }) => when.includes('forced-colors'))]
  const bodyOf = (selector: string) => forced.find((rule) => rule.selector === selector)?.body
  expect(bodyOf(':is(.button.chip:is([aria-pressed=true], [aria-current=true]), .day[aria-current], .log-day[aria-current])')).toMatch(/background: Highlight;.* color: HighlightText; forced-color-adjust: none;/)
  // a border that is not seen is painted there: only today has its ring
  expect(bodyOf('.log-day:not(.is-today, [aria-current])')).toContain('border-color: Canvas;')
  expect(bodyOf('.log-day.is-log:not([aria-current])::after')).toContain('background: CanvasText;')
  expect(bodyOf('.outline-list .palette-pick:not([aria-current])')).toContain('border-left-color: Canvas;')
})
it('what Tab goes to stops clear of the header, the filter and the head of its table, by no number of a page’s own', () => {
  const [tab] = RULES.filter(({ selector }) => selector.startsWith(':where(main, .beside-page) :where(a[href], button, input'))
  expect(tab?.body).toContain('scroll-margin-top: calc(var(--over) + var(--filters, 0px) + var(--thead, 0px) + 10px);')
  const own = RULES.filter(({ selector, body }) => /scroll-margin(-top)?: (?!0|inherit)/.test(body) && !body.includes('var(--over') && !selector.endsWith('.filters-panel'))
  expect(own.map(({ selector }) => selector)).toEqual([])
})
it('no head of a table is seen through, as it stays over the rows', () => {
  const through = RULES.filter(({ selector, body }) => /\bthead\b|\bth\b/.test(selector) && !/tbody|\.printed/.test(selector) && /background: (none|transparent)/.test(body))
  expect(through.map(({ selector }) => selector)).toEqual([])
})
it('the filters beside a list stay as it scrolls, and scroll by themselves where the window is lower', () => {
  const [its] = RULES.filter(({ selector, body }) => selector === 'aside[aria-label=Filters]' && body.includes('position'))
  expect([its?.when, its?.body]).toEqual(['@container (min-width: 761px)', expect.stringMatching(/position: sticky; top: calc\(var\(--over\) \+ 12px\); max-height: calc\(var\(--room\) - 24px\); overflow-y: auto;/)])
})
it('focus mode takes the menu, the header, the tabs and the line of help away, and no more by the styles', () => {
  const gone = RULES.filter(({ selector, body }) => selector.includes('.is-focused') && body.includes('display: none'))
  expect(gone.map(({ selector }) => selector)).toEqual([':root.is-focused :is(#app > nav, .beside > :is(header, .open-tabs), .editor-foot)'])
})
it('of two pages in a narrow window the one under the other is not seen', () => {
  expect(RULES.find(({ selector }) => selector === '.panes > .beside-page[inert]')).toEqual({ when: '@media (max-width: 999.98px)', selector: '.panes > .beside-page[inert]', body: ' visibility: hidden; ' })
  expect(RULES.find(({ selector }) => selector === '.panes > .beside-page')?.body).toMatch(/margin-left: -100%; z-index: 14;/) // over the other, where that shows
})
it('a list in the header is as high as the window has room for, and scrolls; the tip of its button is gone', () => {
  expect(RULES.find(({ selector }) => selector === 'header .pop-list')?.body).toMatch(/max-height: calc\(100vh - var\(--header, 53px\) - 4px\); overflow-y: auto;/)
  const [shows, hides] = ['.button:hover .tip, .button:focus-visible .tip, .button.told .tip', '.button[aria-expanded=true]:has(+ .pop-list) > .tip'].map((one) => RULES.findIndex(({ selector }) => selector === one))
  expect(shows).toBeGreaterThan(0)
  expect(hides).toBeGreaterThan(shows as number)
  expect(RULES[hides as number]?.body).toContain('display: none;')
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
