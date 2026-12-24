// A box that is light has dark text wherever it is put: the list of warnings is shown on a page and
// in the notice, whose own text is white.
import { afterEach, expect, it } from 'vitest'
import { type App, createApp, h } from 'vue'
import css from '../src/style.css?raw'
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
function contrast(el: Element): number {
  const [light, dark] = [brightness(getComputedStyle(el).color), brightness(behind(el))].sort((a, b) => b - a) as [number, number]
  return (light + 0.05) / (dark + 0.05)
}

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
