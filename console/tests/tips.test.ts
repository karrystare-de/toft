// A tip stays in the window: a button at an edge of it has its tip moved back in, or the page would get a bar
// to scroll sideways with. happy-dom lays nothing out: how wide a tip is, and where it hangs, is said here.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { close, open, type ShownPage } from './page'

let hangs = { left: 0, width: 0 }
beforeEach(() => {
  vi.spyOn(document.documentElement, 'clientWidth', 'get').mockReturnValue(700)
  const was = Element.prototype.getBoundingClientRect
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    if (!this.matches('.tip')) return was.call(this)
    const by = Number.parseFloat((this as HTMLElement).style.translate || '0')
    return new DOMRect(hangs.left + by, 60, hangs.width, 24)
  })
})
afterEach(() => { close(); vi.restoreAllMocks() })
const button = (page: ShownPage) => page.the('header button', 'Open this page in a new tab')
const moved = (page: ShownPage) => button(page).querySelector<HTMLElement>('.tip')?.style.translate

it.each([
  ['over the right edge', { left: 660, width: 157 }, '-121px'],
  ['over the left edge', { left: -70, width: 120 }, '74px'],
  ['in the window', { left: 300, width: 157 }, ''],
  ['wider than the window: it begins in it', { left: 100, width: 900 }, '-96px'],
])('is moved back in from %s, for the pointer and for the focus', async (_where, place, by) => {
  const page = await open('/l/acme/runs')
  hangs = place
  button(page).dispatchEvent(new Event('pointerover', { bubbles: true }))
  expect(moved(page)).toBe(by)
  button(page).blur()
  button(page).querySelector<HTMLElement>('.tip')?.style.removeProperty('translate')
  button(page).focus()
  expect(moved(page)).toBe(by)
})
it('goes back to its own place as the window has room again', async () => {
  const page = await open('/l/acme/runs')
  hangs = { left: 660, width: 157 }
  button(page).focus()
  hangs = { left: 300, width: 157 }
  button(page).dispatchEvent(new Event('pointerover', { bubbles: true }))
  expect(moved(page)).toBe('')
})
