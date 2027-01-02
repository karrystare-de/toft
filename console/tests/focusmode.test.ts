// Focus mode: what goes from around a text, what stays as its reader must know it, how it is left, and that
// the text and the focus stay where they were (`focusmode.ts`).
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { goAnd, stayPut } from '../src/editor/sight'
import { focusing, useFocusMode } from '../src/focusmode'
import { fold, folded } from '../src/menu'
import { NAMES_NOTHING, nextAct, show } from '../src/notices'
import { keepers } from '../src/screens/documents/keeper'
import { beside } from '../src/tabs'
import { REAL } from './answers'
import { opened, useEditors } from './hands'
import { type Answers, close, later, open, refused, settled, type ShownPage, START } from './page'

const { documents: DOCS, daily: DAILY, designs: DESIGNS } = REAL
const AT = '/api/levels/acme'
const ID = DOCS.document.id
const HERE = `/l/acme/documents/${ID}`
const OTHER = '01OTHER'
const one = (id: string, title: string, text: string) => ({ ...DOCS.document, id, title, text, draft: false, place: null })
const served = (more: Answers = {}): Answers => ({
  [`${AT}/documents`]: DOCS.list, [`${AT}/documents/words`]: DOCS.words, [`${AT}/runs`]: { runs: [], more: false },
  [`${AT}/documents/${ID}`]: one(ID, 'Retention', '# Keep\n\nSeven years.\n'), [`${AT}/documents/${OTHER}`]: one(OTHER, 'Orders', 'What orders are.\n'),
  ...Object.fromEntries([ID, OTHER].flatMap((id) => [[`${AT}/artifacts/${id}`, { ...DOCS.linked, links: [] }], [`POST ${AT}/artifacts/${id}/visit`, {}], [`POST ${AT}/documents/${id}/place`, {}], [`POST ${AT}/documents/${id}/draft`, { ...DOCS.drafted, edit: 9 }]])), ...more,
})
const editor = (page: ShownPage, nth = 0): EditorView => {
  const view = EditorView.findFromDOM(page.all('.editor')[nth]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor: ${page.text}`)
  return view
}
const ready = (page: ShownPage, nth = 0) => vi.waitFor(async () => { await settled(); editor(page, nth) }, { timeout: 5000 })
async function shown(more: Answers = {}, address = HERE): Promise<ShownPage> {
  const page = await open(address, served(more))
  await ready(page)
  await settled()
  return page
}
/** What is around the text now, and whether the shell is hidden. */
const around = (page: ShownPage) => ['.crumbs', '.about-document', '.document-panel', '.design-sections', '.design-stages', '.days', '.day-log aside'].filter((part) => page.all(part).length)
const isHidden = () => document.documentElement.classList.contains('is-focused')
const inText = (page: ShownPage, nth = 0) => document.activeElement === page.all('.editor')[nth]

beforeEach(() => { fold(false) })
afterEach(async () => {
  for (const keeper of [...keepers]) keeper.drop()
  beside.value = null
  close()
  await nextTick()
  expect([isHidden(), focusing.value]).toEqual([false, false])
})

describe('focus mode', () => {
  it('leaves the text, its title and whether it is saved, and takes the rest away; its key brings all back', async () => {
    const page = await shown()
    const before = around(page)
    expect(before).toEqual(['.crumbs', '.about-document', '.document-panel'])
    editor(page).dispatch({ selection: { anchor: 9 } })
    await page.press('F8')
    expect([around(page), isHidden(), inText(page), editor(page).state.selection.main.head]).toEqual([[], true, true, 9])
    expect([page.the('h1', '').textContent, page.all('.saved-line, [class*=saved]').length > 0, page.button('Save version').isConnected]).toEqual(['Retention', true, true])
    expect(page.all('button').filter((button) => /^(Pin|More)/.test(button.textContent ?? ''))).toEqual([])
    await page.press('F8')
    expect([around(page), isHidden(), inText(page)]).toEqual([before, false, true])
  })
  it('is there by its button, and the button that ends it stays in sight', async () => {
    const page = await shown()
    await page.click(page.button('Focus mode'))
    expect(isHidden()).toBe(true)
    await page.click(page.button('Leave focus mode'))
    expect([isHidden(), page.button('Focus mode').isConnected]).toEqual([false, true])
  })
  it('Esc in the text is the text’s own, and outside it ends focus mode', async () => {
    const page = await shown()
    await page.press('F8')
    await page.press('Escape', editor(page).contentDOM)
    expect(isHidden()).toBe(true)
    page.button('Save version').focus()
    await page.press('Escape')
    expect(isHidden()).toBe(false)
    await page.press('Escape') // it has nothing to end now
    expect(isHidden()).toBe(false)
  })
  it('what had the focus and goes gives it to the text', async () => {
    const page = await shown()
    page.button('Backlinks').focus()
    await page.press('F8')
    expect([isHidden(), inText(page)]).toEqual([true, true])
  })
  it('says that what was typed is not saved', async () => {
    const page = await shown({ [`POST ${AT}/documents/${ID}/draft`]: () => refused(500, 'BROKEN', 'It broke.', '') })
    await page.press('F8')
    editor(page).dispatch({ changes: { from: 0, insert: 'More. ' }, userEvent: 'input' })
    await later(3000)
    expect(page.all('.unkept')).toHaveLength(1)
    expect([page.text.includes('what you typed is only on this page'), isHidden()]).toEqual([true, true])
  })
  it('says that the text was changed elsewhere, and asks which of the two goes on', async () => {
    let now = one(ID, 'Retention', '# Keep\n\nSeven years.\n')
    const page = await shown({ [`${AT}/documents/${ID}`]: () => now, [`POST ${AT}/documents/${ID}/draft`]: () => refused(409, 'CHANGED_ELSEWHERE', 'It was changed.', '') })
    await page.press('F8')
    now = { ...now, text: '# Keep\n\nTen years.\n', edit: now.edit + 5 }
    editor(page).dispatch({ changes: { from: 0, insert: 'More. ' }, userEvent: 'input' })
    await later(6000)
    expect([page.all('.unkept, .apart').length > 0, isHidden()]).toEqual([true, true])
  })
  it('a notice with its Undo shows in it', async () => {
    const page = await shown()
    await page.press('F8')
    show({ text: 'Changed.', act: nextAct('Undo', () => undefined), on: NAMES_NOTHING })
    await settled()
    expect(page.the('.notice', '').textContent).toContain('Changed.')
  })
  it('stays from one text to the next, and ends with a page that has none', async () => {
    const [hit] = REAL.search.artifacts
    const page = await shown({ [`${AT}/search`]: { artifacts: [{ ...hit, id: OTHER, type: 'document', kind: 'note', name: 'Orders', level: 'tenant', snippet: 'What orders are.', in_text: false }], more: false }, [`${AT}/commands`]: { operations: [] } })
    await page.press('F8')
    await page.press('Ctrl+K')
    await page.fill('Search and commands', 'orders')
    await later(700)
    await page.press('Enter')
    await vi.waitFor(() => expect(window.location.pathname).toContain(OTHER))
    await ready(page)
    expect([page.the('h1', '').textContent, around(page), isHidden()]).toEqual(['Orders', [], true])
    await page.press('Tab') // out of the text, where G is a letter
    page.button('Save version').focus()
    await page.press('G')
    await page.press('R')
    await settled()
    expect([window.location.pathname, isHidden()]).toEqual(['/l/acme/runs', false])
    await page.press('Alt+ArrowLeft')
    await ready(page)
    expect([isHidden(), around(page).length]).toEqual([false, 3])
  })
  it('ends where the text is not there any more, and can be left while one is on its way', async () => {
    let answer: () => unknown = () => new Promise(() => undefined)
    const [hit] = REAL.search.artifacts
    const page = await shown({
      [`${AT}/search`]: { artifacts: [{ ...hit, id: OTHER, type: 'document', kind: 'note', name: 'Orders', level: 'tenant', snippet: 'What orders are.', in_text: false }], more: false }, [`${AT}/commands`]: { operations: [] },
      [`${AT}/documents/${OTHER}`]: () => answer(),
    })
    const goes = async () => {
      await page.press('F8')
      await page.press('Ctrl+K')
      await page.fill('Search and commands', 'orders')
      await later(700)
      await page.press('Enter')
      await vi.waitFor(() => expect(window.location.pathname).toContain(OTHER))
    }
    await goes()
    expect([isHidden(), page.text.includes('Asking for the document')]).toEqual([true, true])
    await page.click(page.button('Leave focus mode'))
    expect(isHidden()).toBe(false)
    await page.press('Alt+ArrowLeft')
    await ready(page)
    answer = () => refused(404, 'DOCUMENT_NOT_FOUND', 'there is no such document', 'Look for it.')
    await goes()
    await later(300)
    expect([isHidden(), page.all('.editor').length]).toEqual([false, 0])
  })
  it('the key of the menu ends it, and the menu is there', async () => {
    const page = await shown()
    await page.press('F8')
    await page.press('Ctrl+\\')
    await settled()
    expect([isHidden(), folded.value, page.all('#app > nav, nav[aria-label="toft console"]').length]).toEqual([false, false, 1])
  })
  it('each text beside another stays at its line, whichever key ends it', async () => {
    const page = await shown()
    beside.value = { level: 'acme', place: `/l/acme/documents/${OTHER}` }
    await ready(page, 1)
    const goes = vi.spyOn(EditorView, 'scrollIntoView')
    const times: number[] = []
    for (const key of ['F8', 'F8', 'F8', 'Ctrl+\\']) {
      goes.mockClear()
      await page.press(key)
      await settled()
      times.push(goes.mock.calls.length)
    }
    expect([times, isHidden()]).toEqual([[2, 2, 2, 2], false])
    goes.mockRestore()
  })
  it('asks nothing of a text whose page went', async () => {
    const asked: string[] = []
    let turn = async (): Promise<void> => undefined
    const [left, right] = ['left', 'right'].map((name) => createApp({
      setup() { turn = useFocusMode(async (change) => { asked.push(name); await change() }, () => undefined) },
      render: () => null,
    }))
    for (const one of [left, right]) one?.mount(document.createElement('div'))
    await turn()
    left?.unmount()
    await turn()
    right?.unmount()
    expect(asked).toEqual(['right', 'left', 'right'])
  })
  it('says beside the title why a text can’t be typed in, which stands in what it hides', async () => {
    const levels = START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
    const page = await shown({ '/api/start': { ...START, levels } })
    const said = () => page.the('.saved-line, .save-line', '').textContent
    expect(said()).not.toContain('archived')
    await page.press('F8')
    expect(said()).toContain('acme is archived: nothing in it can be changed')
    close()
    const trashed = await shown({ [`${AT}/documents/${ID}`]: { ...one(ID, 'Retention', 'Seven years.\n'), status: 'trashed' } })
    await trashed.press('F8')
    expect([trashed.the('.trash-note', '').textContent, trashed.the('.saved-line, .save-line', '').textContent]).toEqual([expect.stringContaining('In the trash'), expect.not.stringContaining('trash')])
  })
  it('says that a very long paragraph is shown as it is, which stood under the text', async () => {
    const page = await shown({ [`${AT}/documents/${ID}`]: one(ID, 'Retention', 'word '.repeat(30_000)) })
    await page.press('F8')
    expect(page.text).toContain('One of its paragraphs is very long')
  })
  it('a menu that was folded opens by that key, and one that was folded stays so by F8', async () => {
    fold(true)
    const page = await shown()
    await page.press('F8')
    await page.press('F8')
    expect([isHidden(), folded.value]).toEqual([false, true])
    await page.press('F8')
    await page.press('Ctrl+\\')
    await settled()
    expect([isHidden(), folded.value]).toEqual([false, false])
  })
  it('Ctrl+K opens in it, and the text has the focus again as that closes', async () => {
    const page = await shown()
    await page.press('F8')
    await page.press('Ctrl+K')
    expect([page.all('.palette').length, isHidden()]).toEqual([1, true])
    await page.press('Escape')
    expect([page.all('.palette').length, isHidden(), inText(page)]).toEqual([0, true, true])
  })
  it('is of both of two documents side by side, and the one that stays keeps it', async () => {
    const page = await shown()
    beside.value = { level: 'acme', place: `/l/acme/documents/${OTHER}` }
    await ready(page, 1)
    expect(page.all('.document-panel')).toHaveLength(2)
    editor(page).focus()
    await page.press('F8')
    expect([page.all('.document-panel').length, page.all('.editor').length, isHidden(), inText(page)]).toEqual([0, 2, true, true])
    beside.value = null
    await settled()
    expect([isHidden(), page.all('.editor').length]).toEqual([true, 1])
  })
  it('of a design takes its stages, its sections and its checklist away', async () => {
    const id = DESIGNS.document.id
    const page = await open(`/l/acme/design/${id}`, { [`${AT}/documents/${id}`]: DESIGNS.document, [`${AT}/documents/words`]: DOCS.words, [`${AT}/designs/${id}`]: DESIGNS.design, [`${AT}/designs/templates`]: DESIGNS.templates })
    await ready(page)
    expect(around(page)).toEqual(expect.arrayContaining(['.design-sections', '.design-stages', '.document-panel']))
    await page.press('F8')
    expect([around(page), page.all('.editor').length]).toEqual([[], 1])
  })
  it('of a day’s log takes the days and what is due away, and says the day and the level', async () => {
    const id = DAILY.offered.id as string
    const page = await open('/l/acme/daily', {
      [`${AT}/daily/today`]: DAILY.offered, [`${AT}/daily/${DAILY.offered.day}`]: DAILY.offered, [`${AT}/daily/due`]: { tasks: [], total: 0 }, [`${AT}/documents/words`]: DOCS.words, [`${AT}/documents/${id}`]: DAILY.log,
    })
    await ready(page)
    const title = page.the('h1', '').textContent
    expect([around(page), page.all('.carry, .carry-box').length]).toEqual([['.crumbs', '.days', '.day-log aside'], page.all('.carry, .carry-box').length])
    await page.press('F8')
    expect([around(page), page.the('h1', '').textContent, page.the('.day-head', '').textContent?.includes('Level acme')]).toEqual([[], title, true])
    expect(page.all('button').filter((button) => /^\s*(Previous|Today|Carry)/.test(button.textContent ?? ''))).toEqual([])
  })
})

describe('the text stays where it was', () => {
  useEditors()
  const boxOf = (view: EditorView, top: number, height: number) => {
    view.scrollDOM.getBoundingClientRect = () => new DOMRect(0, top, 400, height)
    Object.defineProperty(view.scrollDOM, 'clientHeight', { configurable: true, value: height })
  }
  /** Where the page scrolls to, after `change`. */
  async function goes(view: EditorView, change: () => void) {
    const sent = vi.spyOn(view, 'dispatch')
    await stayPut(view, async () => { change() })
    const [spec] = sent.mock.calls.at(-1) as unknown as [{ effects: { value: { range: { head: number }; y: string; yMargin: number } } }]
    const { range, y, yMargin } = spec.effects.value
    return [range.head, y, yMargin]
  }
  it('with the line of the cursor as far down as it was, or as far as there is room', async () => {
    const view = opened(`${'Line.\n'.repeat(50)}Here¦\n`)
    boxOf(view, 100, 600)
    vi.spyOn(view, 'coordsAtPos').mockReturnValue(new DOMRect(0, 500, 0, 20))
    const { head } = view.state.selection.main
    expect(await goes(view, () => { boxOf(view, 30, 800) })).toEqual([head, 'start', 400])
    boxOf(view, 100, 600)
    const [at, y, margin] = await goes(view, () => { boxOf(view, 200, 300) })
    expect([at, y]).toEqual([head, 'start'])
    expect(margin).toBeLessThan(300 - view.defaultLineHeight)
  })
  it('and the page goes to the text, where its reader had scrolled past it', () => {
    const view = opened(`${'Line.\n'.repeat(50)}# Last\n¦`)
    const into = vi.spyOn((view.root as ShadowRoot).host, 'scrollIntoView').mockImplementation(() => undefined)
    goAnd(view, 300, true)
    expect(into.mock.calls).toEqual([[{ block: 'nearest' }]])
  })
  it('with the first line that shows, while the cursor is out of sight', async () => {
    const view = opened(`¦${'Line.\n'.repeat(50)}`)
    boxOf(view, 100, 600)
    vi.spyOn(view, 'coordsAtPos').mockReturnValue(null)
    vi.spyOn(view, 'lineBlockAtHeight').mockReturnValue(view.lineBlockAt(60))
    expect(await goes(view, () => { boxOf(view, 30, 800) })).toEqual([60, 'start', 0])
  })
})
