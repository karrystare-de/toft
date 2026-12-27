// Which level its owner works in, as the page says it: with what they do there, and with nothing that a
// page does by itself. The capture window begins in the last one (`toft capture --window`).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { close, later, madeBy, open, settled } from './page'

const has = { focus: true, hidden: false }
beforeEach(() => {
  Object.assign(has, { focus: true, hidden: false })
  vi.spyOn(document, 'hasFocus').mockImplementation(() => has.focus)
  vi.spyOn(document, 'hidden', 'get').mockImplementation(() => has.hidden)
})
afterEach(() => { close(); vi.restoreAllMocks() })
const MINUTES = 60_000

/** The window has the keyboard no more; `frame`: a frame in it has that. */
async function goes(frame = false): Promise<void> {
  has.focus = frame
  window.dispatchEvent(new Event('blur'))
  await settled()
}
async function comes(): Promise<void> {
  has.focus = true
  window.dispatchEvent(new Event('focus'))
  await settled()
}
async function hides(isHidden: boolean): Promise<void> {
  has.hidden = isHidden
  document.dispatchEvent(new Event('visibilitychange'))
  await settled()
}

describe('a level is worked in', () => {
  it('as a page of it is opened, and Global is none', async () => {
    const page = await open('/l/acme/runs')
    expect(page.worked).toEqual(['acme'])
    await page.press('Alt+3')
    await page.press('Alt+0')
    expect(page.worked).toEqual(['acme', 'borealis'])
    await page.press('Alt+2')
    expect(page.worked).toEqual(['acme', 'borealis', 'acme'])
  })
  it('as another page of it is opened, but not said with each of many', async () => {
    const page = await open('/l/acme/runs')
    await page.click(page.link('Tasks'))
    expect(page.worked).toEqual(['acme'])
    await later(6000) // a command in JupyterLab's own terminal may have been of another
    await page.click(page.link('Runs'))
    expect(page.worked).toEqual(['acme', 'acme'])
  })
  it('as its owner comes back to its window or its tab, however short they were away', async () => {
    const page = await open('/l/acme/runs')
    await goes()
    await later(300)
    await comes()
    expect(page.worked).toEqual(['acme', 'acme'])
    await goes()
    await hides(true)
    await later(5 * MINUTES)
    expect(page.worked).toHaveLength(2)
    has.focus = true // the tab hears of that after it shows
    await hides(false)
    await comes()
    expect(page.worked.slice(2)).toEqual(['acme', 'acme'])
  })
  it('as its owner comes back to JupyterLab in it, of which this page hears nothing', async () => {
    const page = await open('/l/acme/runs')
    await goes(true)
    await later(1000)
    expect(page.worked).toEqual(['acme', 'acme'])
    await later(5 * MINUTES)
    expect(page.worked).toHaveLength(2)
    has.focus = false
    await later(1000)
    has.focus = true
    await later(1000)
    expect(page.worked).toHaveLength(3)
  })
  it('as something is changed in it, from Global too', async () => {
    const UNSORTED = { id: 'C1', kind: 'note', level: 'borealis' }
    const page = await open('/global/tenants', { 'POST /api/levels/borealis/inbox/capture': { ...UNSORTED, ...madeBy('R1', { level: 'borealis' }) } })
    expect(page.worked).toEqual([])
    const { post } = await import('../src/api')
    await post('/api/levels/borealis/inbox/capture', { text: 'Call Anna' })
    await settled()
    expect(page.worked).toEqual(['borealis'])
  })
})

describe('a level is not worked in', () => {
  it('by a page that is only left open, however long, or wakes where nobody looks', async () => {
    const page = await open('/l/acme/runs')
    await goes()
    await later(30 * MINUTES)
    await hides(true)
    await later(30 * MINUTES)
    await hides(false) // the window over it was closed, and another one has the keyboard
    await later(MINUTES)
    expect(page.worked).toEqual(['acme'])
  })
  it('by a page that is loaded behind another one', async () => {
    has.focus = false
    has.hidden = true
    const page = await open('/l/acme/runs')
    await later(MINUTES)
    expect(page.worked).toEqual([])
    has.hidden = false
    await comes()
    expect(page.worked).toEqual(['acme'])
  })
  it('by what comes of a call after its level was left', async () => {
    let answer: ((said: object) => void) | undefined
    const page = await open('/l/acme/runs', { 'POST /api/levels/acme/slow': () => new Promise((done) => { answer = done }) })
    const { post } = await import('../src/api')
    const slow = post('/api/levels/acme/slow')
    await page.press('Alt+3')
    answer?.(madeBy('R1'))
    await slow
    await later(6000)
    expect(page.worked).toEqual(['acme', 'borealis'])
  })
  it('by a page of a level that there is not', async () => {
    const page = await open('/l/nowhere/runs')
    expect(page.worked).toEqual([])
  })
})

it('says it again with what is done next, when the console could not note it', async () => {
  let noted = false
  const page = await open('/l/acme/runs', { 'POST /api/worked': () => ({ noted }) })
  await later(1000)
  expect(page.worked).toEqual(['acme']) // it does not ask again by itself
  noted = true
  await page.click(page.link('Tasks'))
  await page.click(page.link('Runs'))
  expect(page.worked).toEqual(['acme', 'acme'])
})
