// The header in one line, whatever is in it and however narrow it is. The sizes here are made up: what they
// are in a browser was looked at in Edge.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { close, counts, focused, later, level, open, type ShownPage, START } from './page'
import { widen } from './width'

const NAME = 'donaudampfschifffahrtsgesellschaft'
const LEVELS = [...START.levels, level('cobalt', 4, 'teal', { status: 'archived', archived_at: '2026-08-28T08:00:00Z' }), level(NAME, 5, 'olive')]
const ANSWERS = { '/api/start': { ...START, levels: LEVELS }, '/api/levels/acme/runs/counts': counts(2) }
const at = () => location.pathname
const row = (page: ShownPage) => page.the('header [role=group]', 'Level')
const one = (page: ShownPage) => page.all('header .one-level')

/** The header is `wide` px, and the row of levels would take `needs`. */
let [wide, needs] = [0, 0]
let resized = () => {}
beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class {
    readonly tell: (entries: object[]) => void
    constructor(tell: (entries: object[]) => void) { this.tell = tell }
    observe(box: Element): void {
      if (!box.matches('header')) return
      const before = resized
      resized = () => { before(); this.tell([{ borderBoxSize: [{ blockSize: 53, inlineSize: wide }], target: box }]) }
    }
    disconnect(): void { return undefined }
    unobserve(): void { return undefined }
  })
  vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function (this: Element) { return this.matches('header') ? wide : 0 })
  vi.spyOn(Element.prototype, 'scrollWidth', 'get').mockImplementation(function (this: Element) { return this.matches('header .segments') ? needs : 0 })
})
afterEach(() => { resized = () => {}; close(); vi.restoreAllMocks() })
async function sized(width: number, row = needs): Promise<void> {
  [wide, needs] = [width, row]
  resized()
  await later(20) // a frame
}

describe('the level switcher', () => {
  it('is a row while that fits beside the rest, and else one button with the name of the level', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await sized(1400, 500)
    expect(one(page)).toEqual([])
    expect(row(page).hasAttribute('inert')).toBe(false)
    await sized(1200)
    expect(one(page).map((button) => button.textContent)).toEqual([expect.stringMatching(/^2acme/)])
    expect(row(page).hasAttribute('inert')).toBe(true)
    await sized(1240)
    expect(one(page)).toEqual([])
    await sized(1000, 200) // with a menu beside it: the board has no row under that
    expect(one(page)).toHaveLength(1)
  })
  it('changes a frame after the header is measured: at once is a fault of the page to a browser', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await sized(1400, 500)
    wide = 1200
    resized()
    await nextTick()
    expect(one(page)).toEqual([])
    await later(20)
    expect(one(page)).toHaveLength(1)
  })
  it('is one button in a narrow window, whatever fits', async () => {
    widen(999)
    const page = await open(`/l/${NAME}/runs`, ANSWERS)
    await sized(999, 100)
    const [button] = one(page)
    expect(button?.getAttribute('aria-label')).toBe(`Level: ${NAME}`)
    expect(button?.querySelector('.tip')?.textContent).toContain(NAME) // it is cut off in the button
  })
  it('opens a list of every level with its key, and the archived ones apart', async () => {
    widen(700)
    const page = await open('/l/acme/runs', ANSWERS)
    one(page)[0]?.focus()
    await page.click(one(page)[0] as HTMLElement)
    const list = page.the('header .pop-list', '')
    expect([...list.querySelectorAll('button, .pop-name')].map((line) => line.textContent?.replace(/\s+/g, ' ').trim())).toEqual([
      '1Personal Alt1', '2acme Alt2', '3borealis Alt3', `5${NAME} Alt5`, '0Global Alt0', 'Archived', expect.stringMatching(/^4cobalt since .*Alt4$/),
    ])
    expect(focused()).toContain('acme')
    await page.press('ArrowDown')
    await page.click(document.activeElement as HTMLElement)
    expect(at()).toBe('/l/borealis/runs')
    expect(page.all('header .pop-list')).toEqual([])
    expect(one(page)[0]?.textContent).toMatch(/^3borealis/)
  })
  it('keeps the key of each level while its list is closed, of an archived one too', async () => {
    widen(700)
    const page = await open('/l/acme/runs', ANSWERS)
    for (const [key, to] of [['Alt+3', '/l/borealis/runs'], ['Alt+4', '/l/cobalt/runs'], ['Alt+0', '/global/runs'], ['Alt+1', '/l/personal/runs']] as const) {
      await page.press(key)
      expect(at()).toBe(to)
    }
    expect(one(page)[0]?.textContent).toMatch(/^1Personal/)
  })
  it('says that a level is archived', async () => {
    widen(700)
    const page = await open('/l/cobalt/runs', ANSWERS)
    expect(one(page)[0]?.textContent).toMatch(/^4cobalt ?archived/)
  })
})

it('names a level that there is none of, without a sign', async () => {
  widen(700)
  const page = await open('/l/nowhere/runs', ANSWERS)
  expect(one(page).map((button) => button.textContent)).toEqual([expect.stringMatching(/^nowhere/)])
})

describe('the rest of the header', () => {
  const running = (page: ShownPage) => page.the('header a.running', '')
  it('says less as it gets narrow, and its name all of it', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    for (const [width, capture, runs] of [[1400, true, '2 running in acme'], [1190, false, '2 running'], [700, false, '2']] as const) {
      await sized(width)
      const button = page.the('header button', 'Capture')
      expect(!!button.querySelector(':scope > .keys'), String(width)).toBe(capture)
      expect(button.querySelector(capture ? '.keys' : '.tip .keys')?.textContent).toBe('CtrlShiftSpace') // its key is seen all the same
      expect(running(page).textContent).toBe(runs)
      expect(running(page).getAttribute('aria-label')).toBe('2 running in acme')
    }
    expect(page.the('header button', 'Capture').classList.contains('icon')).toBe(true)
  })
  it('keeps the keys of what it has no room for', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await sized(640)
    expect(page.the('header button', 'Open this page in a new tab').classList.contains('no-room')).toBe(true)
    await page.press('Alt+A')
    expect(page.all('.open-tab')).toHaveLength(2)
  })
})
