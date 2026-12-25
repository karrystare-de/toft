// Where a list opens: under its button, unless that is past the page's edge. The test page draws
// nothing, so each place is given here.
import { afterEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick } from 'vue'
import PopList from '../src/components/PopList.vue'

afterEach(() => { vi.restoreAllMocks() })

const WINDOW = { width: 1000, height: 700 }
interface Place { left: number; top: number; width?: number; height?: number }
/** The list, opened at a place of the window, or of `pane`, a page beside another one. */
async function opened({ left, top, width = 300, height = 200 }: Place, pane?: { left: number; width: number; bar: number }) {
  vi.spyOn(document.documentElement, 'clientWidth', 'get').mockReturnValue(WINDOW.width)
  vi.spyOn(document.documentElement, 'clientHeight', 'get').mockReturnValue(WINDOW.height)
  const header = document.body.appendChild(document.createElement('header'))
  const panes = document.body.appendChild(document.createElement('div'))
  panes.className = 'panes'
  const side = panes.appendChild(document.createElement('section'))
  vi.spyOn(header, 'offsetHeight', 'get').mockReturnValue(60)
  vi.spyOn(side, 'clientWidth', 'get').mockReturnValue((pane?.width ?? 0) - (pane?.bar ?? 0))
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    return this === side ? new DOMRect(pane?.left, 0, pane?.width, WINDOW.height) : new DOMRect(left, top, width, height)
  })
  const app = createApp(() => h(PopList, { name: 'Some' }, () => h('button', 'One')))
  app.mount(pane ? side : header)
  await nextTick()
  const list = document.querySelector<HTMLElement>('.pop-list')
  const where = [list?.style.marginLeft, list?.classList.contains('up')]
  app.unmount()
  document.body.replaceChildren()
  return where
}

it('opens under its button', async () => {
  expect(await opened({ left: 100, top: 100 })).toEqual(['', false])
})
it('goes to the left as far as it would be past the edge of the page, and 12 px more', async () => {
  expect(await opened({ left: 750, top: 100 })).toEqual(['-62px', false])
})
it('is never past the left edge for that', async () => {
  expect(await opened({ left: 40, top: 100, width: 1200 })).toEqual(['-28px', false])
})
it('goes above its button where there is no room below, unless there is none above either', async () => {
  expect(await opened({ left: 100, top: 600 })).toEqual(['', true])
  expect(await opened({ left: 100, top: 270, height: 500 })).toEqual(['', false])
  expect(await opened({ left: 100, top: 390, height: 320 })).toEqual(['', false]) // it would be under the header
})
it('stays inside the page beside another one, and clear of its scrollbar', async () => {
  expect(await opened({ left: 300, top: 100 }, { left: 0, width: 500, bar: 15 })).toEqual(['-127px', false])
  expect(await opened({ left: 660, top: 100 }, { left: 500, width: 500, bar: 0 })).toEqual(['', false])
})
