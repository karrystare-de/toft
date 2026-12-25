// The rows of a list with the keyboard: `rows.ts`, which every page that marks its rows has. The runs
// stand for them here; that each page has it is in tests/lists.test.ts.
import { afterEach, describe, expect, it } from 'vitest'
import { beside, shownTabs } from '../src/tabs'
import { type Answers, type Asked, close, counts, later, open, row, settled, type ShownPage } from './page'

afterEach(() => { beside.value = null; close() })
const RUNS = '/api/levels/acme/runs'

/** A level with the runs `has.runs`, `size` to a page. */
function level(first: string, size = 50) {
  const has = { runs: [...first] }
  const answers: Answers = {
    [RUNS]: ({ query }: Asked) => {
      const of = has.runs.filter((id) => (!query.before || id < query.before) && (!query.find || query.find.toUpperCase().includes(id)))
      return { runs: of.slice(0, size).map((id) => row(id)), more: of.length > size }
    },
    [`${RUNS}/counts`]: () => counts(has.runs.length),
  }
  for (const id of 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') {
    answers[`${RUNS}/${id}`] = { ...row(id), artifacts: [], asks_for: [], result: null }
    answers[`${RUNS}/${id}/log`] = { log: null, note: null, size: 0, live: false }
  }
  return { has, answers }
}
const field = (page: ShownPage) => page.the('input[type=search]', 'Filter runs') as HTMLInputElement
/** The run whose row has the focus, or what else has it. */
function at(): string {
  const now = document.activeElement as HTMLElement
  return now.closest<HTMLElement>('[data-row]')?.dataset.row ?? now.getAttribute('aria-label') ?? now.tagName
}
const ids = (page: ShownPage) => page.all('[data-row]').map((one) => one.dataset.row).join('')
/** What the focus was on after each of `keys`. */
async function went(page: ShownPage, ...keys: string[]): Promise<string> {
  const been = []
  for (const key of keys) {
    await page.press(key)
    been.push(at())
  }
  return been.join(' ')
}
async function inRows(first = 'EDCBA', size?: number) {
  const { has, answers } = level(first, size)
  const page = await open('/l/acme/runs', answers)
  field(page).focus()
  await page.press('ArrowDown')
  return { page, has }
}

describe('walking', () => {
  it('goes from the filter to the first row, from row to row, and from the first one back to the filter', async () => {
    const { page } = await inRows('CBA')
    expect(at()).toBe('C')
    expect(document.activeElement?.matches('a.strong')).toBe(true) // its link, so it is read out, and Enter opens it
    expect(await went(page, 'ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowUp', 'ArrowUp')).toBe('B A A B C Filter runs')
  })
  it('leaves what is typed in the filter as it was, and the caret where it was', async () => {
    const { page } = await inRows('CBA')
    await page.type('Filter runs', 'abc')
    field(page).focus()
    field(page).setSelectionRange(1, 1)
    expect(await went(page, 'ArrowDown', 'ArrowUp')).toBe('C Filter runs')
    expect([field(page).value, field(page).selectionStart]).toEqual(['abc', 1])
  })
  it('goes to the first and the last, and a screen on and back', async () => {
    const { page } = await inRows('ZYXWVUTSRQPONMLKJIHGFEDCBA')
    // happy-dom lays nothing out: ten rows are a screen then
    expect(await went(page, 'End', 'Home', 'PageDown', 'PageDown', 'PageDown', 'PageUp', 'PageUp', 'PageUp')).toBe('A Z P F A K U Z')
  })
  it('goes on as far as both rows still show, where a page has a size', async () => {
    const { page } = await inRows('ZYXWVUTSRQPONMLKJIHGFEDCBA')
    window.innerHeight = 500
    page.all('[data-row]').forEach((one, at) => { one.getBoundingClientRect = () => new DOMRect(0, 300 + at * 100, 900, 100) })
    expect(await went(page, 'PageDown', 'PageDown', 'PageUp', 'End', 'PageUp', 'PageDown', 'PageDown')).toBe('V R V A E A A')
    const event = new KeyboardEvent('keydown', { key: 'PageDown', bubbles: true, cancelable: true })
    document.activeElement?.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true) // the page does not scroll away from it
  })
  it('goes on from whatever has the focus in a row', async () => {
    const { page } = await inRows('CBA')
    const cell = document.createElement('button')
    page.all('[data-row=B] td')[0]?.append(cell)
    cell.focus()
    expect(await went(page, 'ArrowDown')).toBe('A')
  })
  it('takes no key that has Ctrl, Alt or Shift held, and none while a letter is composed', async () => {
    const { page } = await inRows('CBA')
    expect(await went(page, 'Ctrl+ArrowDown', 'Shift+ArrowDown', 'Shift+End', 'Ctrl+End')).toBe('C C C C')
    field(page).focus()
    for (const composing of [{ isComposing: true }, { keyCode: 229 }]) {
      const event = new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true, ...composing } as KeyboardEventInit)
      field(page).dispatchEvent(event)
      await settled()
      expect([at(), event.defaultPrevented]).toEqual(['Filter runs', false])
    }
  })
  it('leaves Home, End and the pages to a field, and Down to one that suggests something', async () => {
    const { page } = await inRows('CBA')
    field(page).focus()
    expect(await went(page, 'End', 'Home', 'PageDown', 'PageUp')).toBe('Filter runs Filter runs Filter runs Filter runs')
    field(page).setAttribute('aria-expanded', 'true')
    expect(await went(page, 'ArrowDown')).toBe('Filter runs')
    field(page).setAttribute('aria-expanded', 'false')
    expect(await went(page, 'ArrowDown')).toBe('C')
  })
  it('leaves the arrows to a field in a row', async () => {
    const { page } = await inRows('CBA')
    const inside = document.createElement('input')
    page.all('[data-row=B] td')[0]?.append(inside)
    inside.focus()
    await page.press('ArrowDown')
    expect(document.activeElement).toBe(inside)
  })
  it('scrolls the page itself while no row has the focus', async () => {
    const { answers } = level('CBA')
    const page = await open('/l/acme/runs', answers)
    for (const key of ['ArrowDown', ' ', 'End']) {
      const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
      document.body.dispatchEvent(event)
      expect(event.defaultPrevented).toBe(false)
    }
    expect(page.all('[data-row]:focus-within')).toEqual([])
  })
  it('lets Space scroll where a row can’t be ticked', async () => {
    await inRows('CBA')
    const event = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true })
    document.activeElement?.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(false)
  })
})

describe('of a list that shows only some of its rows', () => {
  const said = () => document.getElementById(document.activeElement?.getAttribute('aria-describedby') ?? '')?.textContent?.trim()
  it('the last one says how many are not there, and no other', async () => {
    const { page } = await inRows('FEDCBA', 2)
    expect(said()).toBeUndefined()
    await page.press('End')
    expect(at()).toBe('E')
    expect(said()).toBe('2 of 6 shown')
    await page.press('Alt+M')
    expect([ids(page), at()]).toEqual(['FEDC', 'E']) // it goes on from where it was
    expect(await went(page, 'ArrowDown')).toBe('D')
    expect(said()).toBeUndefined()
    expect(await went(page, 'ArrowDown')).toBe('C')
    expect(said()).toBe('4 of 6 shown')
  })
  it('says those of its own side', async () => {
    const { page } = await inRows('FEDCBA', 2)
    await page.press('End')
    await page.press('Alt+J')
    await settled()
    const side = page.the('.beside-page', '')
    side.querySelector<HTMLElement>('input[type=search]')?.focus()
    await page.press('ArrowDown')
    await page.press('End')
    expect(side.contains(document.getElementById(document.activeElement?.getAttribute('aria-describedby') ?? ''))).toBe(true)
  })
})

describe('opening', () => {
  it('is Ctrl+Enter for a tab, and Alt+Enter for beside', async () => {
    const { page } = await inRows('CBA')
    await page.press('ArrowDown')
    await page.press('Ctrl+Enter')
    expect([location.pathname, shownTabs.value.length]).toEqual(['/l/acme/runs/B', 2])
    expect(document.activeElement?.id).toBe('main')
    await page.press('Alt+PageUp')
    expect([location.pathname, at()]).toEqual(['/l/acme/runs', 'B']) // the tab is where it was left
    await page.press('ArrowUp')
    await page.press('Alt+Enter')
    expect(location.pathname).toBe('/l/acme/runs')
    expect(beside.value).toEqual({ level: 'acme', place: '/l/acme/runs/C' })
    expect(document.activeElement?.matches('.beside-page')).toBe(true)
  })
  it('opens one, however long the key is held', async () => {
    const { page } = await inRows('CBA')
    const event = new KeyboardEvent('keydown', { key: 'Enter', ctrlKey: true, repeat: true, bubbles: true, cancelable: true })
    document.activeElement?.dispatchEvent(event)
    await settled()
    expect([event.defaultPrevented, shownTabs.value.length, location.pathname]).toEqual([true, 1, '/l/acme/runs'])
    expect(page.all('.beside-page')).toEqual([])
  })
})

describe('a list that changes under its reader', () => {
  it('keeps the focus where it is, and scrolls nothing, as a new row comes', async () => {
    const { page, has } = await inRows('CBA')
    await page.press('ArrowDown')
    window.scrollTo(0, 340)
    has.runs = [...'EDCBA']
    await later(6000)
    expect([ids(page), at(), window.scrollY]).toEqual(['EDCBA', 'B', 340])
    expect(document.activeElement?.isConnected).toBe(true)
  })
  it.each([['the next one', 'C', 'EDBA', 'B'], ['the one before, of the last', 'A', 'EDC', 'C'], ['the next that is still there', 'D', 'EA', 'A'], ['the first of others', 'D', 'ZY', 'Z']])('goes to %s when the row is gone', async (_, from, now, to) => {
    const { page, has } = await inRows('EDCBA')
    while (at() !== from) await page.press('ArrowDown')
    has.runs = [...now]
    await later(6000)
    expect(at()).toBe(to)
    expect(document.activeElement?.matches('a.strong')).toBe(true)
  })
  it('stays where it is on the screen as rows come and go above it', async () => {
    const { page, has } = await inRows('MLKJIHGFEDCBA')
    window.innerHeight = 400
    const scroller = document.scrollingElement as HTMLElement
    const lay = (of: HTMLElement[]) => { for (const one of of) one.getBoundingClientRect = () => new DOMRect(0, 200 + page.all('[data-row]').indexOf(one) * 50 - scroller.scrollTop, 900, 50) }
    const onScreen = () => document.activeElement?.closest('tr')?.getBoundingClientRect().top
    const next = async (...runs: string[]) => {
      has.runs = runs
      const append = Element.prototype.insertBefore
      Element.prototype.insertBefore = function insertBefore<T extends Node>(this: Element, node: T, before: Node | null): T {
        if (node instanceof HTMLElement && node.matches('[data-row]')) lay([node])
        return append.call(this, node, before) as T
      }
      await later(6000)
      Element.prototype.insertBefore = append
    }
    lay(page.all('[data-row]'))
    for (let n = 0; n < 6; n += 1) await page.press('ArrowDown')
    scroller.scrollTop = 300
    window.dispatchEvent(new Event('scroll'))
    expect([at(), onScreen()]).toEqual(['G', 200])
    await next(...'PONMLKJIHGFEDCBA')
    expect([at(), onScreen(), scroller.scrollTop]).toEqual(['G', 200, 450])
    await next(...'PONGFEDCBA')
    expect([at(), onScreen(), scroller.scrollTop]).toEqual(['G', 200, 150])
    scroller.scrollTop = 0 // at its start a page stays there: the new one is what shows
    await next(...'QPONGFEDCBA')
    expect([at(), scroller.scrollTop]).toEqual(['G', 0])
  })
  it('goes to the filter when no row is left', async () => {
    const { page, has } = await inRows('CBA')
    has.runs = []
    await later(6000)
    expect([ids(page), at()]).toEqual(['', 'Filter runs'])
  })
  it('takes no Enter and no Space for a moment after the focus went to another row by itself', async () => {
    const { page, has } = await inRows('CBA')
    has.runs = [...'BA']
    await later(5000)
    expect(at()).toBe('B')
    const press = (init: KeyboardEventInit) => {
      const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init })
      document.activeElement?.dispatchEvent(event)
      return event.defaultPrevented
    }
    expect([press({ key: 'Enter' }), press({ key: ' ' }), press({ key: 'Enter', ctrlKey: true })]).toEqual([true, true, true])
    await settled()
    expect(shownTabs.value).toHaveLength(1)
    expect(await went(page, 'ArrowDown')).toBe('A') // who walks on looks at it
    expect(press({ key: 'Enter' })).toBe(false)
  })
  it('has the row again when the list was away for a while, unless its reader went on', async () => {
    const { page, has } = await inRows('CBA')
    await page.press('ArrowDown')
    has.runs = []
    await later(6000)
    expect(at()).toBe('Filter runs')
    has.runs = [...'DCBA']
    await later(6000)
    expect(at()).toBe('B')
    has.runs = []
    await later(6000)
    await page.press('x', field(page))
    has.runs = [...'CBA']
    await later(6000)
    expect([ids(page), at()]).toEqual(['CBA', 'Filter runs'])
  })
  it('gives nothing the focus that a reader took away himself', async () => {
    const { page, has } = await inRows('CBA')
    ;(document.activeElement as HTMLElement).blur()
    await later(10)
    has.runs = [...'BA']
    await later(6000)
    expect(document.activeElement).toBe(document.body)
    expect(ids(page)).toBe('BA')
  })
})

describe('back', () => {
  /** Open the run `id` with Enter, which a browser makes a click of. */
  async function openRow(page: ShownPage, id: string) {
    while (at() !== id) await page.press('ArrowDown')
    await page.click(document.activeElement as HTMLElement)
    expect(location.pathname).toBe(`/l/acme/runs/${id}`)
  }
  it.each([
    ['has the row that was opened', 'EDCBA', 'C'], ['has it under new ones', 'JIHGFEDCBA', 'C'], ['has the next one, when it is gone', 'EDBA', 'B'],
    ['has the one before, when no later one is there', 'ED', 'D'], ['has the first one, when all of them are gone', 'ZYX', 'Z'],
  ])('%s', async (_, now, to) => {
    const { page, has } = await inRows('EDCBA')
    await openRow(page, 'C')
    has.runs = [...now]
    await page.press('Alt+ArrowLeft')
    await later(6000)
    expect([location.pathname, ids(page), at()]).toEqual(['/l/acme/runs', now, to])
    expect(document.activeElement?.matches('a.strong')).toBe(true)
  })
  it('has it after the rows that were asked for', async () => {
    const { page } = await inRows('FEDCBA', 2)
    await page.press('Alt+M')
    await openRow(page, 'C')
    await page.press('Alt+ArrowLeft')
    expect([ids(page), at()]).toEqual(['FEDC', 'C'])
  })
  it('goes on from there', async () => {
    const { page } = await inRows('EDCBA')
    await openRow(page, 'C')
    await page.press('Alt+ArrowLeft')
    expect(await went(page, 'ArrowDown', 'ArrowUp', 'ArrowUp')).toBe('B C D')
  })
  it('has it beside too, and each side its own', async () => {
    const { page } = await inRows('EDCBA')
    await page.press('Alt+J') // the same page beside this one
    await settled()
    const side = page.the('.beside-page', '')
    side.querySelector<HTMLElement>('input[type=search]')?.focus()
    expect(await went(page, 'ArrowDown', 'ArrowDown', 'ArrowDown')).toBe('E D C')
    expect(side.contains(document.activeElement)).toBe(true)
    await page.click(document.activeElement as HTMLElement)
    expect(side.querySelector('h1')?.textContent).toBe('db.query')
    await page.press('Alt+ArrowLeft', side)
    expect([side.contains(document.activeElement), at()]).toEqual([true, 'C'])
    await page.press('Alt+V')
    expect([side.contains(document.activeElement), at()]).toEqual([false, 'E'])
    await page.press('Alt+V')
    expect([side.contains(document.activeElement), at()]).toEqual([true, 'C'])
  })
  it('has the row that a page beside was opened from, when that closes', async () => {
    const { page } = await inRows('EDCBA')
    await page.press('ArrowDown')
    await page.press('Alt+Enter')
    expect(document.activeElement?.matches('.beside-page')).toBe(true)
    await page.press('Alt+J')
    expect([page.all('.beside-page').length, at()]).toEqual([0, 'D'])
    await page.press('Alt+Enter')
    const close = page.button('Close this side')
    close.focus()
    await page.click(close)
    expect([page.all('.beside-page').length, at()]).toEqual([0, 'D'])
  })
  it('keeps nothing of it in the browser', async () => {
    const { page } = await inRows('EDCBA')
    await openRow(page, 'C')
    expect([JSON.stringify(window.history.state).includes('EDCBA'), window.localStorage.length, window.sessionStorage.length]).toEqual([false, 0, 0])
  })
})
