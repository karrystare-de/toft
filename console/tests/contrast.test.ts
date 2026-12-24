// A box that is light has dark text wherever it is put: the list of warnings is shown on a page and
// in the notice, whose own text is white.
import { afterEach, expect, it } from 'vitest'
import css from '../src/style.css?raw'

afterEach(() => { document.head.innerHTML = document.body.innerHTML = '' })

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

const WARNINGS = '<ul class="warnings"><li><span class="code">TITLE_TAKEN</span> <i>why</i><div class="fix"><b>How to fix:</b> so</div></li></ul>'
it.each([
  ['a page', WARNINGS],
  ['the notice', `<div class="notice"><span class="notice-said">Added <span class="notice-hint">so</span>${WARNINGS}</span></div>`],
  ['the notice of a failure', `<div class="notice failed"><span class="notice-said">Not added${WARNINGS}</span></div>`],
  ['a dialog', `<div class="form-box">${WARNINGS}</div>`],
  ['Ctrl+K', `<div class="palette">${WARNINGS}</div>`],
  ['a question', `<div class="confirm">${WARNINGS}</div>`],
])('every word of a warning can be read in %s', (_, html) => {
  document.head.innerHTML = `<style>${css}</style>`
  document.body.innerHTML = html
  const poor = [...document.body.querySelectorAll('*')].filter((el) => contrast(el) < 4.5)
  expect(poor.map((el) => `${el.className || el.tagName} ${contrast(el).toFixed(1)}`)).toEqual([])
})
