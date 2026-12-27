// Where other texts say a document's title in plain words, on its page: each place with its sentence,
// and "Link it", which changes that place alone, with an Undo.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { moveOn } from '../src/screens/documents/unlinked'
import { keepers } from '../src/screens/documents/keeper'
import type { Saying, Unlinked } from '../src/screens/documents/shapes'
import { REAL } from './answers'
import { type Answers, type Asked, close, focused, later, open, refused, settled, type ShownPage, undoneBy } from './page'

const { documents: DOCS } = REAL
const LEVEL = '/api/levels/acme'
const ID = DOCS.document.id
const NONE: Unlinked = { why: null, read_only: false, documents: [], more: false }
const [real] = DOCS.unlinked.documents as [Saying]
const place = (start: number, more: object = {}) => ({ start, end: start + 6, before: 'Of the ', words: 'orders', after: ' of a day.', ...more })
const plan: Saying = { id: 'P', title: 'Plan', kind: 'note', edit: 3, places: [place(7), place(40, { before: '', after: '' })], more: 0 }
const book: Saying = { id: 'B', title: 'Runbook', kind: 'runbook', edit: 1, places: [place(0)], more: 4 }

const answers = (found: object | ((asked: Asked) => unknown), more: Answers = {}): Answers => ({
  [`${LEVEL}/documents/words`]: DOCS.words,
  [`${LEVEL}/documents/${ID}`]: { ...DOCS.document, draft: false },
  [`${LEVEL}/artifacts/${ID}`]: DOCS.linked,
  [`POST ${LEVEL}/artifacts/${ID}/visit`]: {},
  [`${LEVEL}/documents/${ID}/unlinked`]: found as object,
  ...more,
})
async function show(found: object | ((asked: Asked) => unknown), more: Answers = {}, isOpen = true): Promise<ShownPage> {
  const page = await open(`/l/acme/documents/${ID}`, answers(found, more))
  await vi.waitFor(async () => {
    await settled()
    if (!EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)) throw new Error('no editor')
  }, { timeout: 5000 })
  if (isOpen) await page.press('Alt+P')
  return page
}
const tab = (page: ShownPage) => page.the('.segment', 'Unlinked')
const panel = (page: ShownPage) => page.the('.document-panel', '').textContent
const presses = (page: ShownPage) => page.all('.backlinks button')
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
})

describe('the places that say the title in plain words', () => {
  it('are counted on their tab as the page opens, and shown by text with the sentence around each', async () => {
    const page = await show({ ...NONE, documents: [plan, book] }, {}, false)
    expect(tab(page).querySelector('.count')?.textContent).toBe('7')
    await page.press('Alt+P')
    expect(tab(page).getAttribute('aria-current')).toBe('true')
    expect(page.all('.backlinks li').map((one) => [...one.querySelectorAll('a, .muted, .place')].map((part) => part.textContent?.trim()))).toEqual([
      ['Plan', 'note', 'Of the orders of a day.', 'orders'], ['Runbook', 'runbook', 'Of the orders of a day.', 'and 4 more times in it'],
    ])
    expect(page.all('.backlinks mark').map((one) => one.textContent)).toEqual(['orders', 'orders', 'orders'])
    expect(page.link('Plan').getAttribute('href')).toBe('/l/acme/documents/P')
    expect(page.of('/unlinked')).toHaveLength(1)
  })
  it('are the server’s own words, with no letter hidden', async () => {
    const page = await show({ ...DOCS.unlinked, documents: [{ ...real, places: [{ ...real.places[0], before: 'a\u202e ' }] }] })
    expect(page.the('.backlinks .place', '').textContent).toBe('a⟨202E⟩ restart slot.')
    expect(page.the('.backlinks li', '').textContent).toContain('On <i>call</i>')
  })
  it('are said to be more than those that show', async () => {
    const page = await show({ ...NONE, documents: [plan], more: true })
    expect(tab(page).querySelector('.count')?.textContent).toBe('2+')
    expect(panel(page)).toContain('Only the texts that changed last are here')
  })
  it('that there are none, or why nobody looked, is said', async () => {
    const page = await show(NONE)
    expect(tab(page).querySelector('.count')?.textContent).toBe('0')
    expect(panel(page)).toContain('No other text says it in plain words')
    for (const [why, says] of [['no_letters', 'has no letter'], ['another', 'Another document has this name']] as const) {
      close()
      const other = await show({ ...NONE, why })
      expect(tab(other).querySelector('.count')).toBeNull()
      expect(panel(other)).toContain(says)
    }
    close()
    const failed = await show(refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.'))
    expect(failed.the('.document-panel [role=alert]', '').textContent).toContain('another call runs')
    expect(panel(failed)).not.toContain('No other text')
  })
  it('are looked for again as the panel is opened later, and now and again while it is open', async () => {
    const page = await show(NONE, {}, false)
    await later(5 * 60_000)
    expect(page.of('/unlinked')).toHaveLength(1)
    await page.press('Alt+P')
    expect(page.of('/unlinked')).toHaveLength(2)
    await later(61_000)
    expect(page.of('/unlinked')).toHaveLength(3)
  })
  it('that are being looked for as the panel opens are not looked for twice', async () => {
    let say: () => void = () => undefined
    const page = await show(() => new Promise((ok) => { say = () => { ok({ ...NONE, documents: [plan] }) } }), {}, false)
    await later(40_000)
    await page.press('Alt+P')
    expect(page.of('/unlinked')).toHaveLength(1)
    say()
    await settled()
    expect([page.of('/unlinked').length, presses(page).length]).toEqual([1, 2])
  })
  it('are looked for again also when the panel was opened right after the page', async () => {
    const page = await show(NONE)
    expect(page.of('/unlinked')).toHaveLength(1)
    await later(61_000)
    expect(page.of('/unlinked')).toHaveLength(2)
    await page.click(page.the('.segment', 'Links')) // and no more once another panel shows
    await later(10 * 60_000)
    expect(page.of('/unlinked')).toHaveLength(2)
  })
  it('have no button where nothing can be changed', async () => {
    const page = await show({ ...NONE, read_only: true, documents: [plan] })
    expect(presses(page)).toEqual([])
    expect(page.all('.backlinks .place')).toHaveLength(2)
  })
})

describe('“Link it”', () => {
  const MADE = `POST ${LEVEL}/documents/P/link_mention`
  it('links the place that was shown, says so, and has an Undo', async () => {
    let now: Unlinked = { ...NONE, documents: [plan] }
    const page = await show(() => now, { [MADE]: () => { now = NONE; return { ...DOCS.mentioned, id: 'P', edit: 4, start: 7, grew: 11, ...undoneBy() } } })
    expect(presses(page).map((one) => one.textContent?.replace('Enter', ''))).toEqual(['Link it in Plan', 'Link it in Plan, 2'])
    await page.click(presses(page)[0] as HTMLElement)
    expect(page.of('/link_mention', 'POST').map(({ body }) => body)).toEqual([{ to: ID, edit: 3, start: 7, end: 13 }])
    expect(page.the('.notice', '').textContent).toContain('Linked “orders” in “Plan” (docs.link_mention).')
    expect(panel(page)).toContain('No other text says it in plain words')
    const before = page.of(`/artifacts/${ID}`).length
    now = { ...NONE, documents: [plan] }
    await page.press('Alt+Z')
    expect(page.of('/undo', 'POST')).toHaveLength(1)
    expect(presses(page)).toHaveLength(2) // it is there again
    expect(page.of(`/artifacts/${ID}`).length).toBeGreaterThan(before) // and so are the links
  })
  it('pressed twice in one text sends the second place where it is after the first', async () => {
    const waits: (() => void)[] = []
    const page = await show({ ...NONE, documents: [plan] }, {
      [MADE]: ({ body }: Asked) => new Promise((done) => { waits.push(() => done({ ...DOCS.mentioned, id: 'P', edit: (body as { edit: number }).edit + 1, start: (body as { start: number }).start, grew: 11, ...undoneBy() })) }),
    })
    const [first, second] = presses(page) as [HTMLElement, HTMLElement]
    await page.click(first)
    await page.click(second)
    await page.click(first) // again: that is none
    expect(page.of('/link_mention', 'POST')).toHaveLength(1)
    waits.shift()?.()
    await settled()
    expect(page.of('/link_mention', 'POST').map(({ body }) => body)).toEqual([
      { to: ID, edit: 3, start: 7, end: 13 }, { to: ID, edit: 4, start: 51, end: 57 },
    ])
    waits.shift()?.()
    await settled()
  })
  it('by the keyboard gives the focus to the next place, and to the tab after the last', async () => {
    let now: Unlinked = { ...NONE, documents: [plan, book] }
    const page = await show(() => now, { [`POST ${LEVEL}/documents/:id/link_mention`]: {} , [MADE]: () => ({ ...DOCS.mentioned, id: 'P', edit: 4, start: 40, grew: 11, ...undoneBy() }) })
    const press = async (at: number) => {
      const one = presses(page)[at] as HTMLElement
      one.focus()
      await page.click(one)
      await settled()
    }
    now = { ...NONE, documents: [{ ...plan, places: [place(7)] }, book] }
    await press(1)
    expect(focused()).toContain('Link it in Runbook')
    now = NONE
    await press(0)
    expect(presses(page)).toEqual([])
    expect(window.document.activeElement).toBe(tab(page))
  })
  it('that is refused changes nothing, says why, and shows the places as they are now', async () => {
    let now: Unlinked = { ...NONE, documents: [plan] }
    const page = await show(() => now, { [MADE]: refused(409, DOCS.mention_changed.error.code, DOCS.mention_changed.error.message, DOCS.mention_changed.error.hint ?? '') })
    now = { ...NONE, documents: [{ ...plan, edit: 9, places: [place(70)] }] }
    await page.click(presses(page)[0] as HTMLElement)
    expect(page.the('.notice', '').textContent).toContain('that text was changed since it was looked at')
    expect(presses(page)).toHaveLength(1)
    await later(1000)
    await page.click(presses(page)[0] as HTMLElement)
    expect(page.of('/link_mention', 'POST')[1]?.body).toEqual({ to: ID, edit: 9, start: 70, end: 76 })
  })
  it('of one of Personal’s sends its id as the tenant has it', async () => {
    const page = await open(`/l/acme/documents/personal:${ID}`, {
      ...answers(NONE), [`${LEVEL}/documents/personal%3A${ID}`]: { ...DOCS.document, id: `personal:${ID}`, level: 'personal', draft: false },
      [`${LEVEL}/artifacts/personal%3A${ID}`]: DOCS.linked, [`${LEVEL}/documents/personal%3A${ID}/unlinked`]: { ...NONE, documents: [plan] },
      [`POST ${LEVEL}/artifacts/personal%3A${ID}/visit`]: {}, [MADE]: { ...DOCS.mentioned, ...undoneBy() },
    })
    await vi.waitFor(async () => { await settled(); tab(page) }, { timeout: 5000 })
    await page.press('Alt+P')
    await page.click(presses(page)[0] as HTMLElement)
    expect((page.of('/link_mention', 'POST')[0]?.body as { to: string }).to).toBe(`personal:${ID}`)
  })
})

it('a place that stands behind the link is as far behind as the link is longer', () => {
  const said = structuredClone(plan)
  moveOn(said, { id: 'P', edit: 4, start: 40, grew: 11 })
  expect([said.edit, ...said.places.map(({ start, end }) => [start, end])]).toEqual([4, [7, 13], [40, 46]])
  moveOn(said, { id: 'P', edit: 5, start: 7, grew: 11 })
  expect([said.edit, ...said.places.map(({ start, end }) => [start, end])]).toEqual([5, [7, 13], [51, 57]])
})
