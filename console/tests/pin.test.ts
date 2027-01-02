// The pin beside the title of every page that can be pinned: one button with one key wherever it stands, and what
// the key says where there is none.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { pageAt } from '../src/recent'
import { newRouter } from '../src/router'
import { addresses, SAMPLES } from './addresses'
import { REAL } from './answers'
import { type Answers, type Asked, close, goTo, later, level as aLevel, open as opened, openLate, refused, settled, START } from './page'
import { kept, Level } from './pinned'

afterEach(close)
type Page = Awaited<ReturnType<typeof opened>>
const ACME = '/api/levels/acme'
const button = (page: Page) => page.all('.pin-it').at(-1) as HTMLElement
const says = (page: Page) => button(page).getAttribute('aria-label')
const PIN = 'Pin this page'
const TAKE_OFF = 'Take the pin off this page'
const notice = (page: Page) => page.all('.notice').map((one) => one.textContent).join()
const why = (page: Page) => [button(page).getAttribute('aria-disabled'), button(page).querySelector('.tip')?.textContent?.trim()]
async function show(path: string, its: Level, more: Answers = {}): Promise<Page> {
  const { at, answers } = SAMPLES[path] ?? { at: path, answers: {} }
  const page = await opened(`/l/acme/${at}`, { ...answers, ...its.answers, ...more })
  await later(5) // Vue takes no event of the very moment in which a page opened
  return page
}
/** What the page at `address` is pinned as. */
const pinned = (address: string) => pageAt(newRouter().resolve(address) as Parameters<typeof pageAt>[0], 'It')
const TRASHED = REAL.library.page.trashed?.id ?? ''
/** Quick capture goes on to the Inbox at once, with its box over it. */
const PAGES = addresses.filter(({ path, address }) => path !== 'capture' && !address.includes(TRASHED) && pinned(address))
const DOCUMENT = Object.keys(SAMPLES['documents/:id']?.answers ?? {}).map((path) => path.split('/').at(-1) ?? '').find((id) => id.length === 26) ?? ''
const AT = `documents/${DOCUMENT}`

describe('the pin beside a title', () => {
  it.each(PAGES.map((one) => [one.address, one] as const))('of %s pins the page and takes that back', async (address, { answers }) => {
    const its = new Level()
    const page = await opened(address, { ...answers, ...its.answers })
    await later(5)
    expect(page.all('.pin-it')).toHaveLength(address.includes('/schedule/') ? 2 : 1) // an entry is over the Schedule, which has its own
    expect([says(page), ...why(page)]).toEqual([PIN, null, expect.stringContaining('Alt')])
    await page.press('Alt+.')
    expect(its.sent).toEqual([['pin', { page: pinned(address)?.page, title: expect.stringMatching(/./) }]])
    expect(says(page)).toBe(TAKE_OFF)
    expect(notice(page)).toMatch(/Pinned as “.+”: G 1 opens it\./)
    await page.press('Alt+Z') // in a document's text Ctrl+Z is the text's own
    expect([its.pins, says(page)]).toEqual([[], PIN])
    await later(1000)
    await page.press('Alt+.')
    await later(1000)
    await page.press('Alt+.')
    expect(its.sent.at(-1)).toEqual(['unpin', { page: pinned(address)?.page }])
    expect([its.pins, says(page)]).toEqual([[], PIN])
  })
  it('of a thing is that of its artifact, by whatever its address calls it', async () => {
    const its = new Level({ pins: [kept(`document:${DOCUMENT}`, 'Notes')] })
    const page = await show('documents/:id', its)
    expect([says(page), button(page).classList.contains('is-pinned')]).toEqual([TAKE_OFF, true])
    await page.click(button(page))
    expect(its.sent).toEqual([['unpin', { id: DOCUMENT }]])
    expect(notice(page)).toContain('“Notes” is no longer pinned.')
    await page.press('Alt+Z')
    expect([its.pins.length, says(page)]).toEqual([1, TAKE_OFF])
  })
  it('of a list with a filter is its own, and can be given a name', async () => {
    const its = new Level({ pins: [kept('runs', 'Runs and jobs')] })
    const page = await show('runs?status=failed', its)
    expect(says(page)).toBe(PIN)
    await page.press('Alt+.')
    expect(its.sent).toEqual([['pin', { page: 'runs?status=failed', title: 'Runs and jobs: Status failed' }]])
    await page.click(page.the('.notice button', 'Give it a name'))
    expect(document.activeElement).toBe(page.the('dialog input', 'Name of this pin'))
  })
  it('of a list whose filter names what is gone is that of the list without it, as the level says', async () => {
    const its = new Level()
    const show = async (at: string, kept: string) => {
      const said = (asked: Asked) => (its.answers[`POST ${its.at}/pin`] as (asked: Asked) => object)({ ...asked, body: { page: kept, title: 'Artifacts' } })
      const page = await opened(at, { ...SAMPLES.artifacts?.answers, ...its.answers, [`POST ${its.at}/pin`]: said })
      await later(5)
      return page
    }
    const page = await show('/l/acme/artifacts?tags=old', 'artifacts')
    await page.press('Alt+.')
    expect([notice(page), says(page)]).toEqual([expect.stringContaining('Pinned as “Artifacts”: G 1 opens it.'), TAKE_OFF])
    expect(notice(page)).not.toContain('Give it a name') // only a list with a filter takes one
    await later(1000)
    await page.press('Alt+.')
    expect([its.sent.at(-1), says(page)]).toEqual([['unpin', { page: 'artifacts' }], PIN])
    close()
    const other = await show('/l/acme/artifacts?tags=old,new', 'artifacts?tags=new')
    await other.press('Alt+.')
    await other.press('Alt+D')
    await other.fill('Name of this pin', 'New ones')
    await other.press('Enter')
    expect(its.sent.at(-1)).toEqual(['rename', { page: 'artifacts?tags=new', name: 'New ones' }])
    expect(other.the('.pinned-as', '').textContent).toContain('New ones')
  })
  it('of a list whose filter names what was gone is its own again once that is back', async () => {
    const its = new Level()
    let isGone = true
    const said = (what: string) => (asked: Asked) => (its.answers[`POST ${its.at}/${what}`] as (asked: Asked) => object)(isGone && what === 'pin' ? { ...asked, body: { page: 'artifacts', title: 'Artifacts' } } : asked)
    const page = await opened('/l/acme/artifacts?tags=old', { ...SAMPLES.artifacts?.answers, ...its.answers, [`POST ${its.at}/pin`]: said('pin') })
    await later(5)
    await page.press('Alt+.')
    isGone = false
    await later(1000)
    await page.press('Alt+.')
    expect([its.pins, says(page)]).toEqual([[], PIN])
    await later(1000)
    await page.press('Alt+.')
    expect([its.pins.map((one) => one.page), says(page)]).toEqual([['artifacts?tags=old'], TAKE_OFF])
    await later(1000)
    await page.press('Alt+.')
    expect([its.pins, says(page)]).toEqual([[], PIN])
  })
  it('of a list is what its own level keeps it as, and not what another one does', async () => {
    const [its, other] = [new Level(), new Level({ name: 'borealis', pins: [kept('artifacts', 'Artifacts')] })]
    const pin = ({ body, ...asked }: Asked) => (its.answers[`POST ${its.at}/pin`] as (asked: Asked) => object)({ ...asked, body: { ...(body as object), page: 'artifacts' } })
    const ofOther = Object.fromEntries(Object.entries(SAMPLES.artifacts?.answers ?? {}).map(([at, said]) => [at.replace('/acme/', '/borealis/'), said]))
    const page = await opened('/l/acme/artifacts?tags=old', { ...SAMPLES.artifacts?.answers, ...ofOther, ...its.answers, ...other.answers, [`POST ${its.at}/pin`]: pin }) // the tag is gone in this one alone
    await later(5)
    await page.press('Alt+.')
    expect(says(page)).toBe(TAKE_OFF)
    await goTo('/l/borealis/artifacts?tags=old')
    await settled()
    expect([location.pathname + location.search, says(page)]).toEqual(['/l/borealis/artifacts?tags=old', PIN])
  })
  it('that was given a name says that name beside the title, and what it is a name for in the menu', async () => {
    const its = new Level({ pins: [kept('runs?status=failed', 'Runs and jobs: Status\u202e failed', { own_name: 'Failed\u202e runs' }), kept('runs', 'Runs and jobs')] })
    const page = await show('runs?status=failed', its)
    expect(page.the('.title-line', '').textContent).toContain('pinned as Failed⟨202E⟩ runs')
    expect(page.all('nav .quick-line a').slice(0, 2).map((one) => one.getAttribute('title'))).toEqual(['Runs and jobs: Status⟨202E⟩ failed. G, then 1', 'page. G, then 2'])
    await page.press('Alt+.')
    expect(page.all('.pinned-as')).toEqual([])
    close()
    expect((await show('runs', its)).all('.pinned-as')).toEqual([]) // it has the name of its page
  })
  it('keeps the focus where it is, and is there for a mouse and for Tab', async () => {
    const page = await show('runs', new Level())
    const field = page.the('input', 'Filter runs')
    field.focus()
    await page.press('Alt+.')
    expect([says(page), document.activeElement]).toEqual([TAKE_OFF, field])
    expect(button(page).tabIndex).toBe(0)
  })
  it('does nothing until it is known whether the page is pinned', async () => {
    const its = new Level({ pins: [kept(`document:${DOCUMENT}`, 'Notes')] })
    let say: () => void = () => undefined
    const page = await openLate(`/l/acme/${AT}`, { ...SAMPLES['documents/:id']?.answers, ...its.answers, [its.at]: () => new Promise((done) => { say = () => done(its.pages()) }) })
    await later(5)
    expect(why(page)).toEqual(['true', 'It is not known yet whether this page is pinned Alt.'])
    await page.press('Alt+.')
    expect(its.sent).toEqual([])
    say()
    await settled()
    expect([says(page), why(page)[0]]).toEqual([TAKE_OFF, null])
  })
  it('is not known where the level did not say', async () => {
    const its = new Level()
    const page = await show('runs', its, { [its.at]: refused(503, 'CATALOG_BUSY', 'it is busy', 'Try again.') })
    expect(why(page)[0]).toBe('true')
    await page.press('Alt+.')
    expect(its.sent).toEqual([])
  })
  it('is no press of a level that is archived, and says so', async () => {
    const its = new Level()
    const page = await show('documents/:id', its, { '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? aLevel('acme', one.number ?? 1, null, { status: 'archived' }) : one)) } })
    expect(why(page)).toEqual(['true', expect.stringContaining('acme is archived')])
    await page.press('Alt+.')
    expect(its.sent).toEqual([])
  })
  it('is none of a document in the trash', async () => {
    const its = new Level()
    const page = await show('documents/:id', its, { [`${ACME}/documents/${DOCUMENT}`]: { ...REAL.documents.document, id: DOCUMENT, status: 'trashed', restore_by: '2027-01-20' } })
    expect(why(page)).toEqual(['true', expect.stringContaining('It is in the trash: restore it first')])
  })
  it('is none of a file in the trash', async () => {
    const sample = addresses.find(({ address }) => address.includes(TRASHED))
    const its = new Level()
    const page = await opened(sample?.address ?? '', { ...sample?.answers, ...its.answers })
    await later(5)
    expect(why(page)).toEqual(['true', expect.stringContaining('It is in the trash: restore it first')])
    await page.press('Alt+.')
    expect(its.sent).toEqual([])
  })
  it('says that a change of it is made while it is taken off, by whatever its address calls it', async () => {
    const its = new Level({ pins: [kept(`document:${DOCUMENT}`, 'Notes')] })
    let say: () => void = () => undefined
    const page = await show('documents/:id', its, { [`POST ${its.at}/unpin`]: (asked: Asked) => new Promise((done) => { say = () => done((its.answers[`POST ${its.at}/unpin`] as (asked: Asked) => object)(asked)) }) })
    await page.press('Alt+.')
    expect(why(page)).toEqual(['true', expect.stringContaining('A change of it is being made')])
    say()
    await settled()
    expect([its.pins, says(page)]).toEqual([[], PIN])
  })
  it('stands at once in the lists of the menu and of the Knowledge home that the thing is beside', async () => {
    const its = new Level()
    const { title } = REAL.documents.document
    const page = await opened('/l/acme/knowledge', {
      ...SAMPLES['documents/:id']?.answers, ...its.answers, [`${ACME}/artifacts/counts`]: { counts: [] }, [`${ACME}/documents/texts`]: { documents: [], more: false },
      [`${ACME}/documents`]: { ...REAL.documents.list, documents: REAL.documents.list.documents.slice(0, 1).map((one) => ({ ...one, id: DOCUMENT, title })) },
    })
    await later(5)
    const texts = (at: string) => page.all(at).map((one) => one.textContent?.trim())
    const pinned = () => [texts('aside.activity h2:first-child + ul a'), texts('nav .quick-line[data-list=Pinned] .nav-label')]
    page.the('main a', title).focus()
    await page.press('Alt+Enter')
    await settled()
    const button = page.all('.beside-page .pin-it')[0] as HTMLElement
    const label = () => button.getAttribute('aria-label')
    expect([pinned(), label()]).toEqual([[[], []], PIN])
    await page.click(button)
    expect([pinned(), label()]).toEqual([[[title], [title]], TAKE_OFF])
    await page.press('Alt+Z')
    expect([pinned(), label()]).toEqual([[[], []], PIN])
  })
  it('says how it is now when it was pinned or taken off elsewhere meanwhile', async () => {
    const its = new Level()
    const page = await show('documents/:id', its)
    its.pins = [kept(AT, 'Notes')]
    await page.press('Alt+.')
    expect(notice(page)).toContain('Nothing changed: it was so already.')
    expect(says(page)).toBe(TAKE_OFF)
    await later(1000)
    its.pins = []
    await page.press('Alt+.')
    expect(notice(page)).toContain('Nothing changed: it was so already.')
    expect(notice(page)).not.toContain('that is not pinned')
    expect(says(page)).toBe(PIN)
  })
  it('says the same on both sides of the window, and the key turns that of the side with the focus', async () => {
    const its = new Level()
    const page = await show('documents/:id', its)
    await page.press('Alt+J')
    await settled()
    const all = () => page.all('.pin-it').map((one) => one.getAttribute('aria-label'))
    expect(all()).toEqual([PIN, PIN])
    await page.press('Alt+.')
    expect([all(), its.sent]).toEqual([[TAKE_OFF, TAKE_OFF], [['pin', { page: AT, title: REAL.documents.document.title }]]])
    await page.press('Alt+Z')
    expect(all()).toEqual([PIN, PIN])
  })
  it('changes once for two quick presses', async () => {
    const its = new Level()
    const page = await show('documents/:id', its)
    await page.press('Alt+.')
    await page.press('Alt+.')
    expect([its.sent.length, says(page)]).toEqual([1, TAKE_OFF])
  })
})

describe('Alt+.', () => {
  /** One key as a keyboard sends it. */
  async function key(name: string, code: string, more: KeyboardEventInit = {}, on: Element = document.activeElement ?? document.body): Promise<void> {
    on.dispatchEvent(new KeyboardEvent('keydown', { key: name, code, altKey: true, bubbles: true, cancelable: true, composed: true, ...more }))
    await settled()
  }
  it.each([
    ['the sign, wherever a keyboard has it', '.', 'KeyE'], ['the key of the sign, where that types another', ':', 'Period'],
    ['the key while an input method composes', 'Process', 'Period'], ['a keyboard of another alphabet', 'ю', 'Period'],
  ])('is %s', async (_, name, code) => {
    const its = new Level()
    await show('runs', its)
    await key(name, code)
    expect(its.sent).toHaveLength(1)
  })
  it.each([['a Latin letter at that place, as Dvorak has V', 'v', 'Period', {}], ['it with Ctrl', '.', 'Period', { ctrlKey: true }], ['it alone', '.', 'Period', { altKey: false }]])('is not %s', async (_, name, code, more) => {
    const its = new Level()
    await show('runs', its)
    await key(name, code, more)
    expect(its.sent).toEqual([])
  })
  it('does its work from inside a text of a document and a SQL box, and writes nothing there', async () => {
    for (const path of ['documents/:id', 'queries/:name', 'scratch']) {
      const its = new Level()
      const page = await show(path, its)
      const text = await vi.waitUntil(() => page.all('main *').map((box) => box.shadowRoot?.querySelector<HTMLElement>('.cm-content')).find(Boolean)) as HTMLElement
      text.focus()
      const before = text.textContent
      await key('.', 'Period', {}, text)
      expect([path, its.sent.length, text.textContent]).toEqual([path, 1, before])
      await close()
    }
  })
  it('turns the pin in focus mode too, where no button shows', async () => {
    const its = new Level()
    const page = await show('documents/:id', its)
    await page.press('F8')
    expect(page.all('.pin-it')).toEqual([])
    await page.press('Alt+.')
    expect([its.sent.length, notice(page)]).toEqual([1, expect.stringContaining('Pinned as')])
  })
  it('says why a page can’t be pinned', async () => {
    const its = new Level()
    const page = await show('sources', its) // still to come
    expect(page.all('.pin-it')).toEqual([])
    await page.press('Alt+.')
    expect(notice(page)).toContain('This page can’t be pinned.')
    await page.press('Alt+0')
    await later(1000)
    await page.press('Alt+.')
    expect(notice(page)).toContain('Global has no pins: its own pages are all in its menu.')
    expect(its.sent).toEqual([])
  })
  it('does not begin a pin for a page that is not there', async () => {
    const its = new Level()
    const page = await show('documents/NONE', its, { [`${ACME}/documents/NONE`]: refused(404, 'DOCUMENT_NOT_FOUND', 'no such document', 'Look for it.') })
    await page.press('Alt+.')
    expect([its.sent, notice(page)]).toEqual([[], expect.stringContaining('There is nothing here to pin.')])
  })
  it('leaves Alt+P to what has it: the day before, in the daily log', async () => {
    const its = new Level()
    const page = await show('daily/:day', its, { [`${ACME}/daily/2026-12-11`]: { ...REAL.daily.earlier, previous: '2026-12-10' } })
    await page.press('Alt+P')
    expect([its.sent, location.pathname]).toEqual([[], '/l/acme/daily/2026-12-10'])
  })
})
