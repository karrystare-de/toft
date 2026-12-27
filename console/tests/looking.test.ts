// What the page says of the thing that a `[[link]]` leads to, before it is opened (`looking.ts`), and
// that looking leaves nothing behind.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { keepers } from '../src/screens/documents/keeper'
import { lookOf } from '../src/screens/documents/looking'
import type { Document, Named, Preview } from '../src/screens/documents/shapes'
import { going } from '../src/shell/going'
import { REAL } from './answers'
import { type Answers, close, later, open, refused, settled, type ShownPage } from './page'

const { documents: DOCS } = REAL
const LEVEL = '/api/levels/acme'
const ID = DOCS.document.id
const PREVIEW = `POST ${LEVEL}/documents/${ID}/preview`
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
})

const named = (more: Partial<Named> = {}): Named => ({ id: '01K00000000000000000000001', type: 'document', name: 'Plan', status: 'active', kind: 'design', heading: null, gone: false, ...more })
const preview = (names: Partial<Named> | null, more: Partial<Preview> = {}): Preview => ({ names: names && named(names), text: 'First.', more: false, section: null, facts: {}, ...more })
const said = (of: Preview, link = 'Plan') => Object.values(lookOf(link, of, '2026-12-27'))

describe('what it says', () => {
  it.each<[string, Preview, unknown[]]>([
    ['a document', preview({}), ['Plan', 'design', 'First.', false, '']],
    ['one with more lines', preview({}, { more: true }), ['Plan', 'design', 'First.\n…', false, '']],
    ['one that was cut in a line', preview({}, { text: 'Fir…', more: true }), ['Plan', 'design', 'Fir…', false, '']],
    ['one with no text', preview({}, { text: '' }), ['Plan', 'design', '', false, 'It has no text yet.']],
    ['a section', preview({ heading: 'Then' }, { section: true }), ['Plan › Then', 'design', 'First.', false, '']],
    ['a section with no text', preview({ heading: 'Then' }, { section: true, text: '' }), ['Plan › Then', 'design', '', false, 'That section has no text yet.']],
    ['a section that is gone', preview({ heading: 'Then' }, { section: false }), ['Plan', 'design', 'First.', false, 'It has no section “Then” any more: this is how it begins.']],
    ['Personal’s, in the trash', preview({ id: 'personal:01K', name: 'personal:Plan', status: 'archived', gone: true }), ['Plan', 'design · archived · Personal', 'First.', false, 'It is in the trash.']],
    ['a task', preview({ type: 'task', kind: null }, { text: '', facts: { status: 'open', due: '2026-12-28', priority: 'high' } }), ['Plan', 'task · open · high priority · due tomorrow', '', false, '']],
    ['a task that waits', preview({ type: 'task', kind: null }, { text: '', facts: { status: 'waiting', due: '2026-12-26', waiting_for: 'the DBA' } }), ['Plan', 'task · waiting · to chase yesterday · for the DBA', '', false, '']],
    ['a query', preview({ type: 'query', kind: null, status: 'archived' }, { text: 'SELECT 1', facts: { engine: 'sqlite' } }), ['Plan', 'query · archived · sqlite', 'SELECT 1', true, '']],
    ['a table', preview({ type: 'lake_table', kind: null }, { text: 'id BIGINT' }), ['Plan', 'lake table', 'id BIGINT', true, '']],
    ['one that can’t be read', preview({}, { text: '', problem: { message: 'the file is gone' } }), ['Plan', 'design', '', false, 'The rest of it can’t be read: the file is gone.']],
    ['nothing', preview(null), ['Plan#x', '', '', false, 'Nothing has that name here. The Links panel lists it.', true]],
  ])('of %s', (_what, of, words) => {
    expect(said(of, of.names ? 'Plan' : 'Plan#x')).toEqual(words)
  })
  it('names a file that is gone without its signs', () => {
    expect(said(preview(null), '![[plan.png]]')).toEqual(['plan.png', '', '', false, 'The library has no file of that name. The Links panel lists it.', true])
  })
})

async function show(more: Answers = {}, text = 'See [[Orders#Set up]].\n'): Promise<{ page: ShownPage; view: EditorView }> {
  const page = await open(`/l/acme/documents/${ID}`, {
    [`${LEVEL}/documents/words`]: DOCS.words, [`${LEVEL}/documents/${ID}`]: { ...DOCS.document, text, draft: false } as Document,
    [`${LEVEL}/artifacts/${ID}`]: DOCS.linked, [`POST ${LEVEL}/artifacts/${ID}/visit`]: {}, [PREVIEW]: DOCS.preview, ...more,
  })
  const find = () => EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); expect(find()).toBeTruthy() }, { timeout: 5000 })
  return { page, view: find() as EditorView }
}
const seen = (view: EditorView) => view.dom.querySelector('.cm-peek')
const rest = async (view: EditorView) => {
  view.dom.querySelector('.cm-mention')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, composed: true, pointerType: 'mouse' }))
  await later(470)
  await settled()
}
async function pressed(page: ShownPage, view: EditorView, at: number): Promise<void> {
  view.dispatch({ selection: { anchor: at } })
  await page.press('Ctrl+Shift+Enter', view.contentDOM)
  await settled()
}

describe('on the page', () => {
  it('the pointer on a link shows what the server says of it, and nothing is kept or changed', async () => {
    const { page, view } = await show()
    const before = page.asked.length
    await rest(view)
    expect(page.asked.slice(before).filter(({ path }) => path.includes('/documents/')).map(({ method, path, body }) => [method, path, body])).toEqual([['POST', `${LEVEL}/documents/${ID}/preview`, { target: 'Orders#Set up' }]])
    expect(seen(view)?.textContent).toContain('Keep <b>orders</b> › Keep')
    expect(seen(view)?.textContent).toContain('For seven years.')
    expect([window.location.search, window.localStorage.length, page.all('.notice').length]).toEqual(['', 0, 0])
  })
  it('Esc closes it alone, also when the focus is not in the text, and G still goes somewhere', async () => {
    const { page, view } = await show({ [`${LEVEL}/documents/${ID}`]: { ...DOCS.document, text: 'See [[Orders]].', draft: false, read_only: true } }) // which takes no focus by itself
    expect(view.hasFocus).toBe(false)
    await rest(view)
    expect(seen(view)).toBeTruthy()
    await page.press('G')
    expect(going.value).toBe('')
    await page.press('Escape')
    expect([going.value, !!seen(view)]).toEqual([null, true])
    await page.press('Escape')
    expect([seen(view), window.location.pathname]).toEqual([null, `/l/acme/documents/${ID}`])
  })
  it('its key shows it at the cursor, and says so when that is in none, or in one with no preview', async () => {
    const { page, view } = await show({}, 'See [[Orders]] and ![[preset:short]].\n')
    await pressed(page, view, 8)
    expect(seen(view)?.textContent).toContain('For seven years.')
    await pressed(page, view, 0)
    expect(page.the('.notice', '').textContent).toContain('The cursor is in no [[link]].')
    await pressed(page, view, 26)
    expect(page.the('.notice', '').textContent).toContain('A saved preset has no preview')
    expect([seen(view), page.of('/preview', 'POST').length]).toEqual([null, 1])
  })
  it('one that can’t be asked for says why, in its place', async () => {
    const { page, view } = await show({ [PREVIEW]: refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.') })
    await rest(view)
    expect(seen(view)?.textContent).toContain('It could not be asked for: another call runs.')
    expect(page.all('.notice')).toEqual([])
  })
  it('a click on it opens what it leads to', async () => {
    const { page, view } = await show({ [`POST ${LEVEL}/documents/${ID}/follow`]: DOCS.named_nothing })
    await rest(view)
    await page.click(seen(view) as HTMLElement)
    expect([page.of('/follow', 'POST').map(({ body }) => body), seen(view)]).toEqual([[{ target: 'Orders#Set up' }], null])
  })
})
