// The `[[links]]` of a document's text, on its page: what links to it, following one, and what its
// page does when what it links to gets another title.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { backlinksOf } from '../src/screens/documents/backlinks'
import { keepers } from '../src/screens/documents/keeper'
import type { Document } from '../src/screens/documents/shapes'
import { openIn } from '../src/screens/artifacts/address'
import type { Link } from '../src/screens/artifacts/shapes'
import { REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage } from './page'

const { documents: DOCS } = REAL
const LEVEL = '/api/levels/acme'
const ID = DOCS.document.id
const OTHER = 'OTHER'
const TEXT = 'One [[Orders#Set up|the setup]] and [[Nobody]].\n\n## Later\n\nEnd.\n'
const ORDERS = 'Orders of a day.\n\n```\n# Set up\n```\n\n## **Set** up ##\n\nThen.\n'
const document_ = (more: object): Document => ({ ...DOCS.document, text: TEXT, draft: false, ...more })
const link = (id: string, more: Partial<Link> = {}): Link => ({
  ...(DOCS.linked.links[0] as Link), id, link_id: `L-${id}-${more.type ?? ''}`, name: `name ${id}`, ...more,
})
const linked = (links: Link[]) => ({ ...DOCS.linked, links })
const names = (more: object | null) => ({ names: more && { ...DOCS.followed.names, ...more }, warnings: [] })

function answers(more: Answers = {}): Answers {
  return Object.assign({
    [`${LEVEL}/documents/words`]: DOCS.words,
    [`${LEVEL}/documents/${ID}`]: document_({}),
    [`${LEVEL}/documents/${OTHER}`]: document_({ id: OTHER, title: 'Orders', text: ORDERS }),
    [`${LEVEL}/artifacts/${ID}`]: DOCS.linked,
    [`${LEVEL}/artifacts/${OTHER}`]: linked([]),
    [`POST ${LEVEL}/artifacts/${ID}/visit`]: {},
    [`POST ${LEVEL}/artifacts/${OTHER}/visit`]: {},
    [`POST ${LEVEL}/documents/${ID}/follow`]: names({ id: OTHER, heading: 'Set up' }),
  }, more)
}
function editor(page: ShownPage): EditorView {
  const view = EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor: ${page.text}`)
  return view
}
async function show(more: Answers = {}): Promise<ShownPage> {
  const page = await open(`/l/acme/documents/${ID}`, answers(more))
  await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
  return page
}
/** The cursor on the first `text`, and Ctrl+Enter. */
async function follow(page: ShownPage, text: string): Promise<void> {
  const view = editor(page)
  view.dispatch({ selection: { anchor: view.state.doc.toString().indexOf(text) } })
  await page.press('Ctrl+Enter', view.contentDOM)
  await settled()
}
/** What each line of the backlinks says. */
const rows = (page: ShownPage) => page.all('.backlinks li').map((row) =>
  [...row.querySelectorAll('a, .muted, .grow:not(a, .muted), .link-type, .pill')].map((one) => one.textContent?.trim()).join('|'))
const at = () => window.location.pathname
/** The line the cursor is in. */
const line = (page: ShownPage) => {
  const { state } = editor(page)
  return state.doc.lineAt(state.selection.main.head).text
}
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
})

describe('what links to a document', () => {
  it('is on its page, first: each opens its source', async () => {
    const page = await show()
    expect(page.the('.segment', 'Backlinks').getAttribute('aria-current')).toBe('true')
    expect(page.the('.segment', 'Backlinks').textContent).toContain('1')
    expect(rows(page)).toEqual(['Why five years|note'])
    await page.click(page.link('Why five years'))
    expect(at()).toBe(`/l/acme/documents/${(DOCS.linked.links[0] as Link).id}`)
  })
  it('is one line for each, with how it links, and those put away last', async () => {
    const page = await show({ [`${LEVEL}/artifacts/${ID}`]: linked([
      link('B', { status: 'archived', name: 'Away' }), link('personal:P', { name: 'personal:Mine' }), link('T', { type: 'explains', end_type: 'task', kind: null }),
      link('T'), link('X', { direction: '->' }), link('run:R', { end_type: 'run', kind: null, name: 'docs.new', type: 'produced_by', status: 'success' }),
      link('personal:Q', { status: 'unread', name: '', end_type: '-', kind: null }),
    ]) })
    expect(rows(page)).toEqual([
      'name T|task|explains', 'personal:Mine|note', 'Away|note|archived', 'docs.new|run|produced_by|succeeded', 'personal:Q|its level could not be read',
    ])
    expect(page.all('.backlinks a').map((one) => one.getAttribute('href'))).toEqual([
      '/l/acme/tasks/T', '/l/acme/documents/personal%3AP', '/l/acme/documents/B', '/l/acme/runs/R',
    ])
    expect(page.the('.segment', 'Backlinks').textContent).toContain('5')
  })
  it('is shown a part at a time when there are very many', async () => {
    const page = await show({ [`${LEVEL}/artifacts/${ID}`]: linked(Array.from({ length: 1000 }, (_, i) => link(`D${i}`))) })
    expect(page.all('.backlinks li')).toHaveLength(100)
    expect(page.the('.backlinks li:nth-child(3)', '').textContent).toContain('name D2')
    await page.press('Alt+M')
    expect(page.all('.backlinks li')).toHaveLength(1000)
  })
  it('has the sentence around each link, two of them on two lines, and only of what a text says', async () => {
    const SAID = `POST ${LEVEL}/documents/${ID}/backlinks`
    const place = (before: string, link: string, after: string) => ({ before, link, after, shows: false })
    const page = await show({
      [`${LEVEL}/artifacts/${ID}`]: linked([link('A'), link('B', { type: 'related_to' }), link('T', { type: 'explains', end_type: 'task', kind: null }), link('personal:P', { status: 'unread' })]),
      [SAID]: { sources: { A: { places: [place('It reads ', '[[Keep\u202e]]', ' at night.'), place('', '[[Keep|it]]', ' too')], times: 25 } } },
    })
    expect(page.of('/backlinks', 'POST').map(({ body }) => body)).toEqual([{ sources: ['A'] }])
    expect(page.all('.backlinks .place').map((one) => one.textContent)).toEqual(['It reads [[Keep⟨202E⟩]] at night.', '[[Keep|it]] too'])
    expect(page.all('.backlinks mark').map((one) => one.textContent)).toEqual(['[[Keep⟨202E⟩]]', '[[Keep|it]]'])
    expect(page.all('.backlinks li')[0]?.textContent).toContain('and 23 more times in it')
  })
  it('is asked for its sentences a hundred at a time, for those that show', async () => {
    const page = await show({ [`${LEVEL}/artifacts/${ID}`]: linked(Array.from({ length: 1000 }, (_, i) => link(`D${i}`))) })
    const many = () => page.of('/backlinks', 'POST').map(({ body }) => (body as { sources: string[] }).sources.length)
    expect(many()).toEqual([100])
    await page.press('Alt+M')
    await settled()
    expect(many()).toEqual([100, ...Array<number>(10).fill(100)])
  })
  it('has the server’s own words for it', async () => {
    const page = await show({ [`POST ${LEVEL}/documents/${ID}/backlinks`]: DOCS.backlinks })
    expect(page.all('.backlinks .place').map((one) => one.textContent)).toEqual(['See [[Keep <b>orders</b>#Keep]].'])
  })
  it('says that there is none yet, and why it can’t be told', async () => {
    const page = await show({ [`${LEVEL}/artifacts/${ID}`]: linked([]) })
    expect(page.the('.document-panel', '').textContent).toContain('Nothing links here yet')
    close()
    const failed = await show({ [`${LEVEL}/artifacts/${ID}`]: refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.') })
    expect(failed.the('.document-panel [role=alert]', '').textContent).toContain('another call runs')
    expect(failed.text).not.toContain('Nothing links here yet')
  })
  it('is no link of its own', () => {
    expect(backlinksOf([link('A', { direction: '->' })])).toEqual([])
  })
})

describe('a panel beside the text', () => {
  const LONG: Answers = {
    [`${LEVEL}/artifacts/${ID}`]: linked(Array.from({ length: 120 }, (_, i) => link(`D${i}`))),
    [`${LEVEL}/documents/${ID}/versions`]: { ...DOCS.versions, more: true },
    [`POST ${LEVEL}/documents/${ID}/draft`]: refused(404, 'DOCUMENT_TRASHED', 'it is in the trash', 'Restore it.'),
  }
  // Backlinks shows first, and its key goes on to Unlinked: so another panel comes before it
  it.each([['Alt+S Alt+B', 'Alt+S'], ['Alt+S', 'Alt+L'], ['Alt+L', 'Alt+S'], ['Alt+L', 'Alt+B']])('that goes with the focus in it (%s, then %s) gives it to the button of the next one', async (first, next) => {
    const page = await show(LONG)
    for (const keys of first.split(' ')) await page.press(keys)
    page.all('.document-panel :is(button, input):not(.segment)')[0]?.focus()
    const had = document.activeElement
    expect(had?.closest('.document-panel')).toBeTruthy()
    await page.press(next)
    expect(had?.isConnected).toBe(false)
    expect(document.activeElement).toBe(page.the('.document-panel .segment[aria-current]', ''))
  })
  it('takes the focus from nothing else', async () => {
    const page = await show(LONG)
    editor(page).focus()
    await page.press('Alt+S')
    expect(document.activeElement?.className).toBe('editor')
  })
  it('has keys no other thing on the page has, also while a text is not kept', async () => {
    const page = await show(LONG)
    editor(page).dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.type' })
    await later(3000)
    expect(page.button('Let it go')).toBeTruthy()
    for (const keys of ['Alt+S', 'Alt+L', 'Alt+B']) {
      await page.press(keys) // a key for two things is an error, which `close` finds
      const shown = page.all('.keys:not(.focused)').map((hint) => [...hint.querySelectorAll('kbd')].map((k) => k.textContent).join('+'))
      expect(shown.filter((key, place) => shown.indexOf(key) < place)).toEqual([])
    }
  })
  it('is the one that was open, for a reader who comes back', async () => {
    const page = await show()
    await page.press('Alt+S')
    await page.click(page.link('Knowledge base'))
    await page.press('Alt+ArrowLeft')
    expect(page.the('.document-panel .segment[aria-current]', '').textContent).toContain('Versions')
  })
})

describe('a [[link]] in the text', () => {
  it.each(REAL.words.types.map(({ type }) => type).filter((type) => type !== 'echo'))('opens a %s on the screen of its type', async (type) => {
    const page = await show()
    const theirs = { id: '01K00000000000000000000777', type, name: 'a/b #1', status: 'active', kind: null }
    page.answers[`POST ${LEVEL}/documents/${ID}/follow`] = names({ ...theirs, heading: null })
    await follow(page, 'Orders')
    expect(at()).toBe(openIn('acme', theirs)) // tests/opens.test.ts says where that is
  })
  it('is followed with Ctrl+Enter, to the section it names', async () => {
    const page = await show()
    await follow(page, 'Orders')
    expect(page.of('/follow', 'POST').map(({ body }) => body)).toEqual([{ target: 'Orders#Set up|the setup' }])
    await vi.waitFor(async () => { await settled(); expect(line(page)).toBe('## **Set** up ##') }, { timeout: 5000 })
    expect(at()).toBe(`/l/acme/documents/${OTHER}`)
    expect(document.activeElement?.className).toBe('editor')
  })
  it('is followed with Ctrl and a click, which leaves the cursor where it is, and with nothing less', async () => {
    const page = await show()
    const view = editor(page)
    const shown = view.contentDOM.querySelector('.cm-mention') as HTMLElement
    const send = (type: string, how: MouseEventInit) =>
      shown.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, composed: true, ...how }))
    /** How many were followed after a click. */
    const clicked = async (how: MouseEventInit) => {
      send('click', how)
      await settled()
      return page.of('/follow', 'POST').length
    }
    page.answers[`POST ${LEVEL}/documents/${ID}/follow`] = DOCS.named_nothing
    expect([await clicked({}), await clicked({ ctrlKey: true, button: 1 }), await clicked({ metaKey: true, button: 2 })]).toEqual([0, 0, 0])
    view.dispatch({ selection: { anchor: 1 } })
    expect(send('mousedown', { ctrlKey: true })).toBe(false) // the editor puts no cursor there
    expect([await clicked({ ctrlKey: true }), await clicked({ metaKey: true })]).toEqual([1, 2])
    expect(view.state.selection.main.head).toBe(1)
    expect(page.of('/follow', 'POST')[0]?.body).toEqual({ target: 'Orders#Set up|the setup' })
  })
  it('is one up to 1,000 characters, as on the server', async () => {
    const [longest, longer] = [1000, 1001].map((many) => 'x'.repeat(many))
    const text = `[[${longest}]] and [[${longer}]]\n`
    const page = await show({ [`${LEVEL}/documents/${ID}`]: document_({ text }), [`POST ${LEVEL}/documents/${ID}/follow`]: DOCS.named_nothing })
    expect([...editor(page).contentDOM.querySelectorAll('.cm-mention')].map((e) => e.textContent)).toEqual([`[[${longest}]]`])
    await follow(page, longest as string)
    await follow(page, longer as string)
    expect(page.of('/follow', 'POST').map(({ body }) => body)).toEqual([{ target: longest }])
  })
  it('has nothing of the text in an address, nor in what the browser keeps', async () => {
    const page = await show()
    await follow(page, 'Orders')
    await vi.waitFor(async () => { await settled(); expect(at()).toContain(OTHER) }, { timeout: 5000 })
    const kept = JSON.stringify([page.asked.map(({ path, query }) => [path, query]), window.history.state, window.location.href])
    expect(kept).not.toMatch(/Set.up|Orders/)
    expect([window.localStorage.length, window.sessionStorage.length]).toEqual([0, 0])
  })
  it('opens there once only: the page that is come back to has the reader where they were', async () => {
    const page = await show()
    await follow(page, 'Orders')
    await vi.waitFor(async () => { await settled(); expect(line(page)).toBe('## **Set** up ##') }, { timeout: 5000 })
    page.the('.segment', 'Versions').focus()
    editor(page).dispatch({ selection: { anchor: 0 } })
    await page.press('Alt+ArrowLeft')
    await page.press('Alt+ArrowRight')
    await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
    expect(line(page)).toBe('Orders of a day.')
  })
  it('of a section that is gone opens the document, and says so', async () => {
    const page = await show({ [`POST ${LEVEL}/documents/${ID}/follow`]: names({ id: OTHER, heading: 'Gone' }) })
    await follow(page, 'Orders')
    await vi.waitFor(async () => { await settled(); expect(page.text).toContain('no section of that name') }, { timeout: 5000 })
    expect(at()).toBe(`/l/acme/documents/${OTHER}`)
  })
  it('to a section of the document itself goes there', async () => {
    const page = await show({ [`POST ${LEVEL}/documents/${ID}/follow`]: names({ id: ID, heading: 'later' }) })
    await follow(page, 'Orders')
    expect([at(), line(page)]).toEqual([`/l/acme/documents/${ID}`, '## Later'])
  })
  it('opens another artifact on its own page', async () => {
    const page = await show({ [`POST ${LEVEL}/documents/${ID}/follow`]: names({ id: 'S', type: 'scope', name: 'raw' }) })
    await follow(page, 'Orders')
    expect(at()).toBe('/l/acme/storage/scopes/raw')
  })
  it('that names nothing says so, and one that can’t be asked for says why', async () => {
    const page = await show({ [`POST ${LEVEL}/documents/${ID}/follow`]: DOCS.named_nothing })
    await follow(page, 'Nobody')
    expect(page.the('.notice', '').textContent).toContain('Nothing has that name here.')
    page.answers[`POST ${LEVEL}/documents/${ID}/follow`] = refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.')
    await follow(page, 'Nobody')
    expect(page.the('.notice', '').textContent).toContain('another call runs')
    await follow(page, 'One')
    expect(page.the('.notice', '').textContent).toContain('The cursor is in no [[link]].')
    expect(at()).toBe(`/l/acme/documents/${ID}`)
    expect(page.of('/follow', 'POST')).toHaveLength(2)
  })
  it('is not followed any more once its page was left', async () => {
    let answer: (said: object) => void = () => {}
    const page = await show({ [`POST ${LEVEL}/documents/${ID}/follow`]: () => new Promise((done) => { answer = done }) })
    await follow(page, 'Orders')
    await page.click(page.link('Knowledge base'))
    answer(names({ id: OTHER }))
    await settled()
    expect(at()).toBe('/l/acme/knowledge')
  })
  it('of a new title is shown with it, and the writer goes on', async () => {
    let now = document_({})
    const page = await show({
      [`${LEVEL}/documents/${ID}`]: ({ query }: Asked) => (query.unless_edit === String(now.edit) ? { ...now, text: null } : now),
      [`POST ${LEVEL}/documents/${ID}/draft`]: ({ body }: Asked) => {
        now = { ...now, text: (body as { text: string }).text, edit: now.edit + 1, draft: true }
        return { ...DOCS.drafted, edit: now.edit }
      },
    })
    const typed = () => editor(page).dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.type' })
    typed()
    await later(2500)
    now = { ...now, text: now.text?.replace('Orders', 'Sales') ?? '', edit: now.edit + 1, renamed: true }
    await later(6000)
    expect(editor(page).state.doc.line(1).text).toBe('xOne [[Sales#Set up|the setup]] and [[Nobody]].')
    expect(page.the('.notice', '').textContent).toContain('Something this document links to has another title now')
    expect(page.text).not.toContain('hanged elsewhere')
  })
})

it('lines that were carried over into a log while its page was typed in are told as such', async () => {
  const page = await show({
    [`POST ${LEVEL}/documents/${ID}/draft`]: ({ body }: Asked) => ({ ...DOCS.drafted, edit: 9, text: `- [ ] Ask Ana\n${(body as { text: string }).text}`, renamed: false }),
  })
  editor(page).dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.type' })
  await later(2500)
  expect(editor(page).state.doc.line(1).text).toBe('- [ ] Ask Ana')
  expect(page.the('.notice', '').textContent).toContain('A line was carried over into this text, taken out of it or ticked, or a name in it was made a link, elsewhere: what you typed has that too.')
  expect(page.text).not.toContain('another title now')
})

it('a rename says in how many texts it changed the title, keeps what was typed, and gives the focus back', async () => {
  let failing = false
  const page = await show({
    [`POST ${LEVEL}/documents/${ID}/draft`]: () => (failing ? refused(413, 'TEXT_TOO_LARGE', 'too long', 'Split it.') : { ...DOCS.drafted, edit: 9, draft: false }),
    [`POST ${LEVEL}/documents/${ID}/rename`]: { ...DOCS.renamed, changed: 2 },
  })
  const rename = async (to: string) => {
    await page.press('Alt+U')
    await page.press('F2')
    await page.fill('Its title', to)
    await page.press('Enter')
    await later(500)
  }
  editor(page).dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.type' })
  await rename('Kept')
  expect(page.asked.filter(({ path }) => /(draft|rename)$/.test(path)).map(({ path }) => path.split('/').at(-1))).toEqual(['draft', 'rename'])
  expect(page.the('.notice', '').textContent).toContain('is called “Kept” now, in the text of 2 documents too (docs.rename).')
  expect(document.activeElement?.textContent).toMatch(/^More/)
  failing = true // what can't be kept stops no rename
  editor(page).dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.type' })
  page.answers[`POST ${LEVEL}/documents/${ID}/rename`] = { ...DOCS.renamed, changed: 1 }
  await rename('Kept on')
  expect(page.the('.notice', '').textContent).toContain('in the text of 1 document too')
})
