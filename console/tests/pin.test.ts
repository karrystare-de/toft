// The Pin in the head of a thing's page: one button with one key wherever it stands, which pins the thing
// that the page shows, in the level that shows it.
import { afterEach, describe, expect, it } from 'vitest'
import { SAMPLES } from './addresses'
import { REAL } from './answers'
import { saysOf } from './buttons'
import { type Answers, type Asked, close, later, level as aLevel, open, refused, settled, START, undoneBy } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const PAGES_OF = `${LEVEL}/pages`
type Page = Awaited<ReturnType<typeof open>>
/** A level that keeps what is pinned, as the console does. */
function level(...first: string[]) {
  const pins = new Set(first)
  const sent: [string, unknown][] = []
  const turn = (what: 'pin' | 'unpin') => ({ body }: Asked) => {
    const { id } = body as { id: string }
    sent.push([what, body])
    if (what === 'pin' ? pins.has(id) : !pins.has(id)) return what === 'pin' ? { runs_made: [] } : refused(404, 'VIEW_NOT_FOUND', 'that is not pinned', 'Its page says what is.')
    const [there, back] = what === 'pin' ? [pins.add.bind(pins), pins.delete.bind(pins)] : [pins.delete.bind(pins), pins.add.bind(pins)]
    there(id)
    return undoneBy(() => { back(id); return {} }, { operation: 'artifacts.views' })
  }
  const pages = () => ({ pins: [...pins].map((id, at) => ({ id, page: null, type: 'document', name: 'It', status: 'active', kind: 'note', gone: false, own_name: null, title: 'It', place: at + 1, at: '2026-12-22T09:00:00+00:00' })), recent: [], opened: 0 })
  return { pins, sent, pages, answers: { [PAGES_OF]: pages, [`POST ${LEVEL}/pages/pin`]: turn('pin'), [`POST ${LEVEL}/pages/unpin`]: turn('unpin') } as Answers }
}
const button = (page: Page) => page.all('.button').find((one) => ['Pin', 'Unpin'].includes(saysOf(one))) as HTMLElement
const says = (page: Page) => saysOf(button(page))
const notice = (page: Page) => page.all('.notice').map((one) => one.textContent).join()

/** Each page that has one. A log and a weekly summary are found by their day, and have none. */
const PAGES = ['documents/:id', 'design/:id', 'library/:id', 'queries/:name', 'lakes/:name', 'pipelines/:name', 'tasks/:id', 'projects/:name', 'presets/:name', 'initiatives/:id', 'artifacts/:id']
async function show(path: string, its: ReturnType<typeof level>, more: Answers = {}): Promise<Page> {
  const { at, answers } = SAMPLES[path] ?? { at: '', answers: {} }
  return open(`/l/acme/${at}`, { ...answers, ...its.answers, ...more })
}
const DOCUMENT = Object.keys(SAMPLES['documents/:id']?.answers ?? {}).map((path) => path.split('/').at(-1) ?? '').find((id) => id.length === 26) ?? ''

describe('Pin', () => {
  it.each(PAGES)('stands on %s, and pins what the page shows', async (path) => {
    const its = level()
    const page = await show(path, its)
    expect(says(page)).toBe('Pin')
    await page.press('Alt+P')
    expect(its.sent).toEqual([['pin', { id: expect.stringMatching(/^(personal:)?\w+$/) as string }]])
    expect(says(page)).toBe('Unpin')
    expect(notice(page)).toMatch(/Pinned .+ \(artifacts\.views\)/)
    await page.press('Alt+Z') // in a document's text Ctrl+Z is the text's own
    expect([...its.pins]).toEqual([])
    expect(says(page)).toBe('Pin')
  })
  it('says “Unpin” of what is pinned already, and an Undo of that pins it again', async () => {
    const its = level(DOCUMENT)
    const page = await show('documents/:id', its)
    expect(says(page)).toBe('Unpin')
    await page.click(button(page))
    expect(its.sent).toEqual([['unpin', { id: DOCUMENT }]])
    expect(notice(page)).toMatch(/Unpinned .+ \(artifacts\.views\)/)
    await page.press('Alt+Z')
    expect([...its.pins]).toEqual([DOCUMENT])
    expect(says(page)).toBe('Unpin')
  })
  it('does nothing until it is known whether the thing is pinned', async () => {
    const its = level(DOCUMENT)
    let say: () => void = () => undefined
    const page = await show('documents/:id', its, { [PAGES_OF]: () => new Promise((done) => { say = () => done(its.pages()) }) })
    expect(button(page).getAttribute('aria-disabled')).toBe('true')
    expect(button(page).textContent).toContain('It is not known yet whether it is pinned')
    await page.press('Alt+P')
    expect(its.sent).toEqual([])
    say()
    await settled()
    expect([says(page), button(page).getAttribute('aria-disabled')]).toEqual(['Unpin', null])
  })
  it('is no press of a level that is archived', async () => {
    const its = level()
    const page = await show('documents/:id', its, { '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? aLevel('acme', one.number ?? 1, null, { status: 'archived' }) : one)) } })
    expect(button(page).getAttribute('aria-disabled')).toBe('true')
    await page.press('Alt+P')
    expect(its.sent).toEqual([])
  })
  it('says how it is now when it was pinned or unpinned elsewhere meanwhile', async () => {
    const its = level()
    const page = await show('documents/:id', its)
    its.pins.add(DOCUMENT)
    await page.press('Alt+P')
    expect(notice(page)).toContain('Nothing changed: it was so already.')
    expect(says(page)).toBe('Unpin')
    await later(1000)
    its.pins.delete(DOCUMENT)
    await page.press('Alt+P')
    expect(notice(page)).toContain('Nothing changed: it was so already.')
    expect(notice(page)).not.toContain('that is not pinned')
    expect(says(page)).toBe('Pin')
  })
  it('is not known where the level did not say, and no Pin then', async () => {
    const its = level(DOCUMENT)
    const page = await show('documents/:id', its, { [PAGES_OF]: refused(503, 'CATALOG_BUSY', 'it is busy', 'Try again.') })
    expect([button(page).getAttribute('aria-disabled'), button(page).textContent]).toEqual(['true', expect.stringContaining('It is not known')])
    await page.press('Alt+P')
    expect(its.sent).toEqual([])
  })
  it('says the same on both sides of the window', async () => {
    const its = level()
    const page = await show('documents/:id', its)
    await page.press('Alt+J')
    await settled()
    const both = () => page.all('.button').map(saysOf).filter((words) => ['Pin', 'Unpin'].includes(words))
    expect(both()).toEqual(['Pin', 'Pin'])
    await page.press('Alt+P')
    expect(both()).toEqual(['Unpin', 'Unpin'])
    await page.press('Alt+Z')
    expect(both()).toEqual(['Pin', 'Pin'])
  })
  it('stands at once in the list of the Knowledge home that the thing is beside', async () => {
    const its = level()
    const title = REAL.documents.document.title
    const page = await open('/l/acme/knowledge', {
      ...SAMPLES['documents/:id']?.answers, ...its.answers, [`${LEVEL}/artifacts/counts`]: { counts: [] }, [`${LEVEL}/documents/texts`]: { documents: [], more: false },
      [`${LEVEL}/documents`]: { ...REAL.documents.list, documents: REAL.documents.list.documents.slice(0, 1).map((one) => ({ ...one, id: DOCUMENT, title })) },
    })
    const pinned = () => page.all('aside.activity .recent a').map((one) => one.textContent)
    page.link(title).focus()
    await page.press('Alt+Enter')
    await settled()
    expect([pinned(), says(page)]).toEqual([[], 'Pin'])
    await page.click(button(page))
    expect([pinned(), says(page)]).toEqual([['It'], 'Unpin'])
    await page.press('Alt+Z')
    expect([pinned(), says(page)]).toEqual([[], 'Pin'])
  })
  it('changes once for two quick presses', async () => {
    const its = level()
    const page = await show('documents/:id', its)
    await page.press('Alt+P')
    await page.press('Alt+P')
    expect(its.sent).toEqual([['pin', { id: DOCUMENT }]])
    expect(says(page)).toBe('Unpin')
  })
  it('is the same of a thing that another page shows, as soon as that says so', async () => {
    const its = level()
    const page = await show('documents/:id', its)
    await page.press('Alt+J')
    await settled()
    its.pins.add(DOCUMENT) // in another tab
    await later(2000) // the page was open for two seconds: what is pinned is asked for again with that
    expect(page.all('.button').map(saysOf).filter((words) => ['Pin', 'Unpin'].includes(words))).toEqual(['Unpin', 'Unpin'])
  })
})
