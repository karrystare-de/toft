// The Knowledge home and the document page (screens 9 and 10), with the server's own answers.
import { redo } from '@codemirror/commands'
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp } from 'vue'
import { hide } from '../src/notices'
import { newRouter } from '../src/router'
import EditorBox from '../src/screens/documents/EditorBox.vue'
import { type Keeper, keepers } from '../src/screens/documents/keeper'
import type { Document } from '../src/screens/documents/shapes'
import { artifactOf, REAL } from './answers'
import { typeIn } from './hands'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage, START, undoneBy } from './page'

const { documents: DOCS } = REAL
const AT = '/api/levels/acme/documents'
const ID = DOCS.document.id
const OLD = DOCS.trashed.id
const TEXT = '# Keep\r\n\nFor seven years.'
let now: Document & { text: string }

/** A server of one document, which it takes texts of; `more` answers besides or instead. */
function served(more: Answers = {}): Answers {
  now = { ...DOCS.document, text: TEXT }
  const about = () => ({ edit: now.edit, draft: now.draft, draft_at: null, latest: now.latest })
  const take = (body: { text?: string }) => {
    if (body.text === undefined || body.text === now.text) return
    now = { ...now, text: body.text, edit: now.edit + 1, draft: true }
  }
  return {
    [AT]: DOCS.list,
    [`${AT}/words`]: DOCS.words,
    [`${AT}/${ID}`]: ({ query }: Asked) => (query.unless_edit === String(now.edit) ? { ...now, text: null } : now),
    [`${AT}/${ID}/versions`]: DOCS.versions,
    [`${AT}/${ID}/diff`]: DOCS.diff,
    [`POST ${AT}/${ID}/draft`]: ({ body }: Asked) => { take(body as object); return { ...DOCS.drafted, ...about() } },
    [`POST ${AT}/${ID}/save`]: ({ body }: Asked) => {
      const { from_version, name = null, ...text } = body as { from_version?: number; name?: string }
      const back = from_version ? undoneBy(() => { now = { ...now, text: `the text of ${from_version + 3}\n`, edit: now.edit + 1 }; return {} }) : {}
      take(from_version ? { text: `the text of ${from_version}\n` } : text)
      const isNew = now.draft
      now = { ...now, latest: now.latest + (isNew ? 1 : 0), draft: false }
      return { ...DOCS.saved, ...about(), version: now.latest, name, new: isNew, ...back }
    },
    [`/api/levels/acme/artifacts/${ID}`]: { ...artifactOf('linked'), artifact: { ...artifactOf('linked').artifact, id: ID, type: 'document' } },
    ...more,
  }
}
/** What a change of the document leaves it as, until it is taken back. */
const leaves = (left: object) => () => {
  const was = now
  now = { ...now, ...left }
  return undoneBy(() => { now = was; return {} })
}
const editor = (page: ShownPage): EditorView => {
  const view = EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor: ${page.text}`)
  return view
}
/** The page of the document, with its editor there. */
async function show(more: Answers = {}, id = ID, level = 'acme'): Promise<ShownPage> {
  const page = await open(`/l/${level}/documents/${encodeURIComponent(id)}`, served(more))
  await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
  return page
}
async function type(page: ShownPage, text: string): Promise<void> {
  const { state } = editor(page)
  editor(page).dispatch({ changes: { from: state.doc.length, insert: text }, userEvent: 'input.type' })
  await settled()
}
const posted = (page: ShownPage, what: string) => page.of(`${ID}/${what}`, 'POST').map(({ body }) => body as Record<string, unknown>)
/** What the notice says, which a menu that is closed may have in it too. */
const noticed = (page: ShownPage) => page.all('.notice').map((one) => one.textContent).join()

afterEach(async () => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
  expect(keepers.size).toBe(0)
  expect([window.localStorage.length, window.sessionStorage.length]).toEqual([0, 0])
})

// -- the home ----------------------------------------------------------------------------------

const COUNTS = { counts: [
  { filter: 'total', value: null, artifacts: 3 }, { filter: 'kind', value: 'decision', artifacts: 1 }, { filter: 'kind', value: 'concept', artifacts: 1 },
  { filter: 'kind', value: 'note', artifacts: 1 }, { filter: 'level', value: 'tenant', artifacts: 2 }, { filter: 'level', value: 'personal', artifacts: 1 }, { filter: 'tag', value: 'orders', artifacts: 1 },
] }
const home = (at = '', more: Answers = {}) => open(`/l/acme/knowledge${at}`, served({ '/api/levels/acme/artifacts/counts': COUNTS, ...more }))

it('lists the documents of the level, and personal’s read-only beside them', async () => {
  const page = await home()
  expect(page.all('tbody tr').map((row) => row.textContent?.replace(/\s+/g, ' ').trim())).toEqual([
    expect.stringMatching(/^Keep <b>orders<\/b> ?decision ?accepted ?#orders ?1/),
    expect.stringMatching(/^Why five years ?note/),
    expect.stringMatching(/read-only here ?Slowly changing ?concept/),
  ])
  expect(page.text).toContain('2 documents in acme, plus 1 from Personal (read-only here).')
  expect(page.text).toContain('3 of 3 shown')
  expect(page.the('td a', 'Slowly changing').getAttribute('href')).toBe(`/l/acme/documents/personal%3A${DOCS.list.documents[2]?.id.slice(9)}`)
  await page.click(page.the('.choice', 'decision').querySelector('input') as HTMLElement)
  await page.click(page.button('#orders'))
  await page.click(page.button('Title'))
  await page.type('Filter documents', 'keep')
  expect(page.of('/documents').at(-1)?.query).toMatchObject({ kind: 'decision', tags: 'orders', sort: 'title', title: 'keep' })
  expect(new URLSearchParams(window.location.search).get('kind')).toBe('decision') // back finds it again
  await page.click(page.button('Clear filters')) // the order stays
  expect(page.of('/documents').at(-1)?.query).toEqual({ limit: '50', sort: 'title' })
})

it('leaves the daily logs out by one press, and says so; a kind that is picked shows whatever is left out', async () => {
  const page = await home()
  const daily = () => page.the('button', 'Without daily logs')
  expect(daily().getAttribute('aria-pressed')).toBe('false')
  await page.click(daily())
  expect([daily().getAttribute('aria-pressed'), new URLSearchParams(window.location.search).get('without_kind')]).toEqual(['true', 'daily log'])
  expect(page.of('/documents').at(-1)?.query).toEqual({ limit: '50', without_kind: 'daily log' })
  expect(page.of('/artifacts/counts').at(-1)?.query).toMatchObject({ without_kind: 'daily log' })
  await page.type('Filter documents', 'keep')
  expect(page.of('/documents/texts').at(-1)?.query).toMatchObject({ text: 'keep', without_kind: 'daily log' })
  await page.click(page.the('.choice', 'decision').querySelector('input') as HTMLElement)
  expect(page.of('/documents').at(-1)?.query).toEqual({ limit: '50', kind: 'decision', title: 'keep' })
  expect(daily().getAttribute('aria-pressed')).toBe('false')
  await page.click(daily()) // every other kind again
  expect(page.of('/documents').at(-1)?.query).toEqual({ limit: '50', without_kind: 'daily log', title: 'keep' })
  await page.click(page.button('Clear filters'))
  expect([daily().getAttribute('aria-pressed'), window.location.search]).toEqual(['false', ''])
})

it('makes a new one of a kind, and opens it with the cursor in its text', async () => {
  const page = await home('', { [`POST ${AT}/new`]: () => ({ ...DOCS.made, id: ID, ...undoneBy() }) })
  now = { ...now, latest: 1, draft: false }
  await page.press('Alt+N')
  expect(page.the('dialog', 'New document').textContent).toContain('Its template fills the page: Notes.')
  await page.fill('Title', '  Keep orders ')
  await page.fill('Kind', 'decision')
  expect(page.the('dialog', 'New document').textContent).toContain('Context · Options · Decision · Consequences')
  await page.press('Ctrl+Enter')
  expect(page.of('/new', 'POST').map(({ body }) => body)).toEqual([{ title: 'Keep orders', kind: 'decision' }])
  expect(window.location.pathname).toBe(`/l/acme/documents/${ID}`)
  await vi.waitFor(async () => { await settled(); expect(document.activeElement?.className).toBe('editor') }, { timeout: 5000 })
  await page.click(page.button('Undo'))
  expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
})

it('makes a new one for an initiative of the level, which its template may name', async () => {
  const names = { initiatives: [
    { id: 'I1', name: 'Billing', status: 'active', level: 'acme' }, { id: 'I2', name: 'Old', status: 'done', level: 'acme' }, { id: 'personal:I3', name: 'personal:Rust', status: 'active', level: 'personal' },
  ] }
  const page = await home('', { '/api/levels/acme/initiatives/names': names, [`POST ${AT}/new`]: () => ({ ...DOCS.made, id: ID, ...undoneBy() }) })
  await page.press('Alt+N')
  expect([...page.the('dialog select[aria-label=Initiative]', '').querySelectorAll('option')].map((one) => one.textContent)).toEqual(['None', 'Billing'])
  await page.fill('Title', 'Keep orders')
  await page.fill('Initiative', 'I1')
  await page.press('Ctrl+Enter')
  expect(page.of('/new', 'POST').map(({ body }) => body)).toEqual([{ title: 'Keep orders', kind: 'note', initiative: 'I1' }])
  expect(page.text).toContain('in “Billing” (docs.new).')
})

it('has no field for an initiative where there is none', async () => {
  const page = await home()
  await page.press('Alt+N')
  expect(page.all<HTMLSelectElement>('dialog select').map((one) => one.labels?.[0]?.textContent?.trim())).toEqual(['Kind'])
})

it('says in the form why one was not made, and keeps what was typed', async () => {
  const page = await home('', { [`POST ${AT}/new`]: refused(409, 'ARTIFACT_EXISTS', 'a document has that title', 'Take another.') })
  await page.press('Alt+N')
  await page.fill('Title', 'Twice')
  await page.press('Ctrl+Enter')
  expect(page.the('dialog', 'New document').textContent).toContain('a document has that title')
  expect((page.all('dialog input')[0] as HTMLInputElement).value).toBe('Twice')
})

it('shows the trash, says when each goes for good, and brings one back', async () => {
  const page = await home('?status=trashed', { [AT]: DOCS.trash, [`${AT}/${OLD}`]: { ...DOCS.document, id: OLD, status: 'active' }, [`POST ${AT}/${OLD}/restore`]: () => undoneBy() })
  expect(page.text).toMatch(/21 Jan \d\d:\d\d/)
  const asked = page.of('/documents').length
  await page.click(page.button('Restore'))
  await page.click(page.button('Restore')) // twice: the second does nothing
  expect(page.of(`${OLD}/restore`, 'POST').length).toBe(1)
  expect(page.of('/documents').length).toBeGreaterThan(asked)
  await page.press('Alt+Z')
  expect(page.of('/changes/RUN1/undo', 'POST').length).toBe(1)
})

it('is not offered at the global level, and says which levels have one', async () => {
  for (const path of ['knowledge', 'documents']) {
    const page = await open(`/global/${path}`, { '/api/levels/acme/artifacts/counts': COUNTS })
    expect(page.text).toContain('The knowledge base belongs to a level')
    expect(page.the('main a', 'acme').textContent).toContain('3 documents')
    expect(page.asked.filter(({ path: asked }) => asked.includes('/documents'))).toEqual([])
    close()
  }
  await open('/l/acme/knowledge')
})

it('offers no change on an archived tenant, and opens what is there', async () => {
  const levels = START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
  const page = await home('', { '/api/start': { ...START, levels } })
  expect(page.button('New document').getAttribute('aria-disabled')).toBe('true')
  expect(page.all('tbody tr').length).toBe(3)
})

// -- the page ----------------------------------------------------------------------------------

it('shows the text as it is kept, and nothing of it is recorded', async () => {
  const page = await show()
  expect(editor(page).state.doc.lines).toBe(3)
  expect(page.of(ID)[0]?.query).toEqual({})
  await later(10_000)
  expect(page.of(ID).at(-1)?.query).toEqual({ unless_edit: String(DOCS.document.edit) })
  expect(page.asked.filter(({ method }) => method === 'POST').map(({ path, body }) => [path, body])).toEqual([['/api/levels/acme/pages/visit', { page: `documents/${ID}`, title: DOCS.document.title }]])
  expect(page.text).toContain('Version 5')
})

it('keeps what is typed as a draft, and as a version after a pause', async () => {
  const page = await show()
  await type(page, ' More.')
  expect(page.text).toContain('it is saved in a moment')
  await later(2500)
  expect(posted(page, 'draft')).toEqual([{ text: `${TEXT} More.`, base: DOCS.document.edit, writer: expect.any(String), number: 1 }])
  expect(page.text).toContain('a version is kept when you pause')
  expect(posted(page, 'save')).toEqual([])
  await later(61_000)
  expect(posted(page, 'save').length).toBe(1)
  expect(page.text).toContain('it is version 6')
})

it('keeps a version under a name with its button, or without one', async () => {
  const page = await show()
  await type(page, '!')
  await page.click(page.button('Save version'))
  expect(posted(page, 'save')).toEqual([])
  await page.fill('Name this version, or leave it empty', 'first')
  await page.press('Enter')
  expect(posted(page, 'save')).toMatchObject([{ text: `${TEXT}!`, name: 'first' }])
  expect(page.text).toContain('Kept version 6 “first” (docs.save).')
  expect(focused()).toContain('Save version')
  await page.click(page.button('Save version'))
  await page.press('Enter')
  expect(posted(page, 'save').at(-1)).not.toHaveProperty('name')
  const saves = posted(page, 'save').length
  await page.click(page.button('Save version'))
  const twice = page.the('.document-acts button', 'Save')
  twice.click()
  twice.click()
  await settled()
  expect(posted(page, 'save').length).toBe(saves + 1)
})

/** Ctrl+S in the text, whose cursor is at `at`. */
async function save(page: ShownPage, at = 4): Promise<void> {
  const view = editor(page)
  view.dispatch({ selection: { anchor: at } })
  view.focus()
  await page.press('Ctrl+S', page.all('.editor')[0])
}
/** Whether the text has the focus, and where its cursor is. */
const cursor = (page: ShownPage) => (document.activeElement === page.all('.editor')[0] && editor(page).hasFocus ? editor(page).state.selection.main.head : null)
const NAME_IT = 'Name it'

it('keeps a version at once with Ctrl+S, and the cursor stays where it was', async () => {
  const page = await show()
  await type(page, '!')
  await save(page)
  expect(posted(page, 'save')).toMatchObject([{ text: `${TEXT}!` }])
  expect(posted(page, 'save')[0]).not.toHaveProperty('name')
  expect(page.all('.document-acts input')).toEqual([])
  expect(page.the('.notice', '').textContent).toContain('Kept version 6 (docs.save).')
  expect(cursor(page)).toBe(4)
})

/** Something of all that shows formatted, with what may look like it and is not. */
const WRITTEN = `# Orders to the lake

We keep **seven** years of *orders*, ~~five~~ as \`orders_raw\`: 2 * 3 * 4, a_b_c, and/or, 1/2, /etc/hosts // no.
See [[Why five years]], [the page](https://example.com/a_b) and ![[chart.png]]. \\*Not italics\\*
- one
* two
\t+ three
9. nine
- [ ] open
- [X] done
> [!NOTE]
> A quote

| Table | Rows |
|:--|--:|
| orders | 1,200 |
|a|\\| b|

\`\`\`sql
SELECT '- [ ]'  -- **no**
\`\`\`
---
<b>Người</b> 👩‍👩‍👧 é\u00a0— “so” …`
/** The document, with nothing written in it yet. */
const EMPTY: Answers = { [`${AT}/${ID}`]: ({ query }: Asked) => ({ ...now, text: query.unless_edit === String(now.edit) ? null : now.text === TEXT ? '' : now.text }) }
it('sends the text as it was typed letter by letter, to the last sign and space', async () => {
  const page = await show(EMPTY)
  const view = editor(page)
  view.focus()
  await typeIn(view, WRITTEN, 'Shift+Enter')
  await page.press('Ctrl+S', page.all('.editor')[0])
  expect(posted(page, 'save').at(-1)?.text).toBe(WRITTEN)
})
it('sends what Enter went on with as it stands there, and what was written to end it', async () => {
  const page = await show(EMPTY)
  const view = editor(page)
  view.focus()
  await typeIn(view, '# Plan\n\n1. one\ntwo\n\n\n- [x] done\nopen\n\n\n> said\n\n\nEnd') // on an empty line Enter ends it, and the next one is a line
  await page.press('Ctrl+S', page.all('.editor')[0])
  expect(posted(page, 'save').at(-1)?.text).toBe('# Plan\n\n1. one\n2. two\n\n- [x] done\n- [ ] open\n\n> said\n\nEnd')
})

it('names what Ctrl+S kept, whatever was typed since, and goes back to where the cursor was', async () => {
  const page = await show({ [`POST ${AT}/${ID}/name_version`]: DOCS.named })
  await type(page, '!')
  await save(page)
  await type(page, ' And on.')
  expect(page.button(NAME_IT).textContent).toContain('D') // the notice does not have the focus: its key does it
  await page.press('Alt+D')
  await page.fill('Name version 6', 'as sent')
  await page.press('Enter')
  expect(posted(page, 'name_version')).toEqual([{ of_version: 6, name: 'as sent' }])
  expect(posted(page, 'save')).toHaveLength(1) // what was typed since is no part of it
  expect(page.text).toContain('Version 6 is called “as sent” now (docs.name_version).')
  expect(cursor(page)).toBe(4)
  await save(page)
  await page.press('Alt+D')
  await page.press('Escape') // or not
  expect(posted(page, 'name_version')).toHaveLength(1)
  expect(cursor(page)).toBe(4)
})

it('says why a name was not taken, and has it still', async () => {
  const page = await show({ [`POST ${AT}/${ID}/name_version`]: refused(400, 'INVALID_PARAMS', 'a version’s name is one line', 'Pass a short one.') })
  await type(page, '!')
  await save(page)
  await page.press('Alt+D')
  await page.fill('Name version 6', 'mine')
  await page.press('Enter')
  expect(page.text).toContain('a version’s name is one line')
  expect((page.all('.document-acts input')[0] as HTMLInputElement).value).toBe('mine')
})

it('says so when Ctrl+S finds nothing new', async () => {
  const page = await show()
  await save(page)
  expect(page.the('.notice', '').textContent).toContain('Nothing changed since version 5.')
  expect(cursor(page)).toBe(4)
})

it('keeps one version for one press, however long its key is held', async () => {
  const page = await show()
  await type(page, '!')
  const [text] = page.all('.editor')
  for (let i = 0; i < 3; i += 1) text?.dispatchEvent(new KeyboardEvent('keydown', { key: 's', code: 'KeyS', ctrlKey: true, bubbles: true, cancelable: true }))
  await settled()
  expect(posted(page, 'save')).toHaveLength(1)
})

it('keeps what was typed since with a Ctrl+S that comes while a save is on its way, once, after that', async () => {
  const page = await show()
  const answered: (() => void)[] = []
  const real = page.answers[`POST ${AT}/${ID}/save`]
  page.answers[`POST ${AT}/${ID}/save`] = async (asked: Asked) => {
    await new Promise<void>((done) => { answered.push(done) })
    return typeof real === 'function' ? (real as (asked: Asked) => unknown)(asked) : real
  }
  const end = async () => { answered.shift()?.(); await settled() }
  await type(page, '!')
  await save(page)
  await type(page, ' More.')
  await save(page)
  await save(page)
  expect(posted(page, 'save')).toHaveLength(1) // that one is on its way
  await end()
  expect(posted(page, 'save').map((body) => (body as { text: string }).text)).toEqual([`${TEXT}!`, `${TEXT}! More.`])
  await end()
  expect(posted(page, 'save')).toHaveLength(2)
  await type(page, ' Last.')
  await save(page)
  await save(page) // with nothing new in it, as of two quick presses
  await end()
  expect(posted(page, 'save')).toHaveLength(3)
  expect(page.the('.notice', '').textContent).toContain('Kept version')
})

it('keeps a version in the middle of a word that an input method makes, but for its own keys', async () => {
  const page = await show()
  await type(page, '!')
  const pressed = (keyCode: number) => {
    const event = new KeyboardEvent('keydown', { key: 's', code: 'KeyS', keyCode, ctrlKey: true, isComposing: true, bubbles: true, cancelable: true })
    page.all('.editor')[0]?.dispatchEvent(event)
    return event.defaultPrevented
  }
  expect(pressed(229)).toBe(false)
  await settled()
  expect(posted(page, 'save')).toEqual([])
  expect(pressed(83)).toBe(true) // else the browser would save the page
  await settled()
  expect(posted(page, 'save')).toHaveLength(1)
})

it('keeps a version with Ctrl+S while its name is typed too, and that one gets the name', async () => {
  const page = await show()
  await type(page, '!')
  await page.click(page.button('Save version'))
  await page.fill('Name this version, or leave it empty', 'first')
  await page.press('Ctrl+S')
  expect(posted(page, 'save')).toHaveLength(1)
  expect(page.all('.notice button').map((one) => one.textContent)).toEqual([expect.stringContaining('Hide')]) // its name is typed already
  await page.press('Enter')
  expect(posted(page, 'save').at(-1)).toMatchObject({ name: 'first' })
})

it('offers no name for a version of a page that is gone', async () => {
  const page = await show()
  await type(page, '!')
  await save(page)
  expect(page.button(NAME_IT)).toBeTruthy()
  await page.click(page.link('Knowledge base'))
  expect(page.the('.notice', '').textContent).toContain('Kept version 6')
  expect(page.the('.notice', '').textContent).not.toContain(NAME_IT)
})

it('says what a version could not do besides: be found by a search, say', async () => {
  const stale = {
    code: 'SEARCH_INDEX_STALE', message: 'the text is kept, but a search does not find it: the search index is damaged',
    hint: 'Make the index again from the documents: toft docs doctor --repair',
  }
  const page = await show({ [`POST ${AT}/${ID}/save`]: { ...DOCS.saved, warnings: [stale] } })
  await page.press('Ctrl+S', page.all('.editor')[0])
  expect(page.text).toContain('Kept version')
  expect(page.text).toContain(stale.message)
  expect(page.text).toContain('toft docs doctor --repair')
})

it('keeps a version as the page is left, and nothing when nothing was typed', async () => {
  const page = await show()
  await type(page, '!')
  await page.click(page.link('Knowledge base'))
  await settled()
  expect([posted(page, 'draft').length, posted(page, 'save').length, keepers.size]).toEqual([1, 1, 0])
  close()
  const other = await show()
  await other.click(other.link('Knowledge base'))
  await later(100_000)
  expect(other.asked.filter(({ method, path }) => method === 'POST' && !path.endsWith('/visit'))).toEqual([])
})

it('shows a text the document does not take, with what to do, and keeps it in the editor', async () => {
  let gone = true
  const no = () => refused(409, 'DOCUMENT_TRASHED', 'that document is in the trash', 'Restore it first.')
  const answers = served()
  const taken = answers[`POST ${AT}/${ID}/draft`] as (asked: Asked) => unknown
  const page = await show({ [`POST ${AT}/${ID}/draft`]: (asked: Asked) => (gone ? no() : taken(asked)), [`POST ${AT}/new`]: { ...DOCS.made, id: OLD }, [`${AT}/${OLD}`]: DOCS.trashed, [`${AT}/${OLD}/versions`]: DOCS.versions })
  await type(page, ' More.')
  await later(2500)
  const box = page.the('.unkept', 'not in the document yet')
  expect(box.textContent).toContain('that document is in the trash')
  expect(editor(page).state.doc.toString()).toContain('More.')
  gone = false
  await page.click(page.button('Send it now'))
  expect(page.all('.unkept')).toEqual([])
  expect(now.text).toBe(`${TEXT} More.`)
  gone = true
  await type(page, ' Again.')
  await later(2500)
  await page.press('Alt+N')
  expect(page.of('/new', 'POST').map(({ body }) => body)).toEqual([{ title: expect.stringMatching(/^Keep <b>orders<\/b> \(kept 2026-12-2\d \d\d:\d\d\)$/), kind: 'decision', text: `${TEXT} More. Again.` }])
  expect(window.location.pathname).toBe(`/l/acme/documents/${OLD}`)
})

it('says what becomes of a text once the console does not answer, or would refuse it again', async () => {
  let gone = false
  const down = () => Promise.reject<Response>(new TypeError('Failed to fetch'))
  let no = down
  const page = await show({ [`${AT}/${ID}`]: () => (gone ? down() : now), [`POST ${AT}/${ID}/draft`]: () => no() })
  gone = true
  await type(page, ' More.')
  await later(6000)
  const box = page.the('.unkept', 'not in the document yet')
  expect(box.textContent).toContain('It stays here, and is sent once the console answers again.')
  expect(page.the('.save-line', '').textContent).toBe('The console does not answer: what you typed is only on this page')
  expect(page.the('.page', 'Keep').textContent?.split('the console does not answer').length).toBe(2) // once
  gone = false
  no = () => Promise.resolve(refused(400, 'TEXT_TOO_LARGE', 'the text is over 10,000,000 bytes', 'Split it.'))
  await page.click(page.button('Send it now'))
  await later(500)
  expect(box.textContent).toContain('sent again once you change it')
  expect(box.textContent).not.toContain('by itself')
})

it('goes on with a console that was started again, once its link was opened, and sends what it holds', async () => {
  const answers = served()
  const taken = answers[`POST ${AT}/${ID}/draft`] as (asked: Asked) => unknown
  let console_: () => Response | Promise<Response> | null = () => null
  const page = await show({ [`${AT}/${ID}`]: () => console_() ?? now, [`POST ${AT}/${ID}/draft`]: (asked: Asked) => console_() ?? taken(asked) })
  console_ = () => Promise.reject<Response>(new TypeError('Failed to fetch'))
  await type(page, ' More.')
  await later(60_000)
  console_ = () => refused(403, 'NO_TOKEN', 'this browser was not let in here', 'Open it.')
  await type(page, ' And more.')
  await later(30_000)
  expect(page.the('.save-line', '').textContent).toBe('The console was started again, and waits for its link: what you typed is only on this page')
  expect(page.the('.unkept', '').textContent).toMatch(/newest link of the terminal .* this page then goes on/)
  expect(now.text).toBe(TEXT)
  console_ = () => null
  document.dispatchEvent(new Event('visibilitychange')) // the reader comes back from the tab of the link
  await settled()
  expect(now.text).toBe(`${TEXT} More. And more.`)
  expect([page.all('.unkept'), page.the('.save-line', '').textContent]).toEqual([[], expect.stringMatching(/^Saved today \d\d:\d\d · a version is kept when you pause$/)])
})

it('takes what is typed along while a new document is made of it', async () => {
  let made: (it: object) => void = () => {}
  const isMade = new Promise<object>((ok) => { made = ok })
  const drafts: unknown[] = []
  const page = await show({
    [`POST ${AT}/${ID}/draft`]: refused(409, 'DOCUMENT_TRASHED', 'that document is in the trash', 'Restore it first.'), [`POST ${AT}/new`]: () => isMade,
    [`${AT}/${OLD}`]: () => ({ ...DOCS.document, id: OLD, text: `${TEXT} More.`, edit: 1 }), [`${AT}/${OLD}/versions`]: DOCS.versions,
    [`POST ${AT}/${OLD}/draft`]: ({ body }: Asked) => { drafts.push((body as { text: string }).text); return { ...DOCS.drafted, edit: 2 } },
    [`POST ${AT}/${OLD}/save`]: { ...DOCS.saved, edit: 2 },
  })
  await type(page, ' More.')
  await later(2500)
  await page.press('Alt+N')
  await page.press('Alt+N') // twice: one is made
  await type(page, ' And this.')
  made({ ...DOCS.made, id: OLD })
  await vi.waitFor(async () => { await settled(); expect(window.location.pathname).toBe(`/l/acme/documents/${OLD}`); editor(page) }, { timeout: 5000 })
  expect(editor(page).state.doc.toString()).toContain('More. And this.')
  await later(2500)
  expect([page.of('/new', 'POST').length, drafts.at(-1)]).toEqual([1, `${TEXT} More. And this.`])
  await page.click(page.link('Knowledge base'))
})

it('asks before it lets go of what was typed', async () => {
  const page = await show({ [`POST ${AT}/${ID}/draft`]: refused(500, 'DISK_FULL', 'the disk is full', 'Make room.') })
  await type(page, ' More.')
  await later(2500)
  await page.click(page.button('Let it go'))
  await later(600)
  await page.press('Enter', page.the('dialog', 'Let go of what you typed?'))
  await vi.waitFor(async () => { await settled(); expect(editor(page).state.doc.toString()).not.toContain('More.') }, { timeout: 5000 })
  expect(page.all('.unkept')).toEqual([])
})

it('shows both texts when another was written meanwhile, and goes on with the one that is chosen', async () => {
  const page = await show({
    [`POST ${AT}/${ID}/draft`]: () => { now = { ...now, text: 'theirs', edit: 9 }; return Response.json(DOCS.stale, { status: 409 }) },
    [`POST ${AT}/${ID}/aside`]: () => ({ mine: 7, theirs: 8, edit: 9 }),
  })
  await page.press('Alt+S')
  await type(page, ' mine')
  const listed = page.of('/versions').length
  await later(2500)
  const box = page.the('.unkept', 'changed elsewhere while you typed')
  expect(page.of('/versions').length).toBe(listed + 1) // both are there now
  expect(box.textContent).toContain('your text is version 7, and the document holds the other one, version 8')
  expect(posted(page, 'aside')).toEqual([{ text: `${TEXT} mine` }])
  expect(editor(page).state.doc.toString()).toContain('mine')
  await page.press('Alt+W')
  expect(page.of('/diff').at(-1)?.query).toMatchObject({ a: '7', b: '8', context: '0' })
  await page.press('Escape')
  await page.press('Alt+N')
  expect(editor(page).state.doc.toString()).toBe('theirs')
  expect(page.all('.unkept')).toEqual([])
})

it('says why what is typed on is not kept beside the other one', async () => {
  let no = false
  const page = await show({
    [`POST ${AT}/${ID}/draft`]: () => { now = { ...now, text: 'theirs', edit: 9 }; return Response.json(DOCS.stale, { status: 409 }) },
    [`POST ${AT}/${ID}/aside`]: () => (no ? refused(400, 'TEXT_TOO_LARGE', 'the text is over 10,000,000 bytes', 'Split it.') : { mine: 7, theirs: 8, edit: 9 }),
  })
  await type(page, ' mine')
  await later(2500)
  no = true
  await type(page, ' and on')
  await later(16_000)
  const box = page.the('.unkept', 'changed elsewhere while you typed')
  expect(box.textContent).toContain('the text is over 10,000,000 bytes')
  expect(box.textContent).toContain('What you typed since is on this page only, and is sent again once you change it.')
  expect(box.textContent).not.toContain('Nothing is lost')
  expect(page.the('.save-line', '').textContent).toContain('Not saved yet')
})

it('never says saved of a letter that an exception kept out of the text', async () => {
  const page = await show()
  const view = editor(page)
  const { dispatch } = view
  view.dispatch = () => { view.dispatch = dispatch; window.dispatchEvent(new ErrorEvent('error', { error: new RangeError('made to fail') })) }
  const line = view.contentDOM.querySelector('.cm-line') as HTMLElement
  line.append('N') // as a browser does it: into the page, where the editor finds it
  view.contentDOM.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }))
  await later(500)
  const LOST = 'The editor did not take what you typed last: copy it, and reload the page'
  expect(page.the('.save-line', '').textContent).toBe(LOST)
  expect(page.the('.not-answered', 'PAGE_FAILED').textContent).toMatch(/Reload the page, but first copy what you typed/)
  await type(page, ' More.')
  await later(5000)
  expect(posted(page, 'draft').at(-1)?.text).toBe(`${TEXT} More.`)
  expect(page.threw()).toBeInstanceOf(RangeError)
  expect(page.the('.save-line', '').textContent).toBe(LOST) // the rest is saved, and that letter is not
})

it('shows a text that was written elsewhere, and says so to one who writes', async () => {
  const page = await show()
  now = { ...now, text: 'theirs', edit: 6 }
  await later(5500)
  expect(editor(page).state.doc.toString()).toBe('theirs')
  expect(page.text).not.toContain('changed elsewhere') // who only reads just reads it
  await type(page, '!')
  await later(2500)
  now = { ...now, text: 'theirs again', edit: 9 }
  await later(5500)
  expect(page.text).toContain('was changed elsewhere: this is its text now')
  await later(20_000)
  expect(page.text).toContain('Changed elsewhere, and shown here as it is now')
  expect(posted(page, 'draft').length).toBe(1)
})

it.each([['the document', 0], ['the text', 1500]])('goes on with the same editor when its page is left and found again before all is kept, and %s is answered first', async (_, late) => {
  let answered = () => {}
  const isAnswered = new Promise<void>((ok) => { answered = ok })
  const answers = served()
  const taken = answers[`POST ${AT}/${ID}/draft`] as (asked: Asked) => object
  const said = answers[`${AT}/${ID}`] as (asked: Asked) => object
  let isLate = false
  const page = await show({
    [`POST ${AT}/${ID}/draft`]: async (asked: Asked) => { await isAnswered; return taken(asked) },
    [`${AT}/${ID}`]: async (asked: Asked) => { if (isLate) await new Promise((ok) => { window.setTimeout(ok, late) }); return said(asked) },
  })
  await type(page, ' More.')
  await page.click(page.link('Knowledge base'))
  isLate = true
  const [keeper] = keepers
  if (!keeper) throw new Error('it is kept already')
  const { attach } = keeper
  keeper.attach = (given) => { window.setTimeout(() => attach(given), 300) } // an editor that loads slowly
  window.history.back()
  await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
  answered()
  await later(400)
  const same = editor(page)
  await type(page, ' And on.')
  await later(6000)
  expect(editor(page)).toBe(same)
  expect([same.state.doc.toString().endsWith(' More. And on.'), now.text]).toEqual([true, `${TEXT} More. And on.`])
})

it('keeps what is typed as its tenant is archived, says so wherever the reader goes, and has it kept once the tenant is back', async () => {
  let status = 'active'
  const levels = () => ({ ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status } : one)) })
  const answers = served()
  const taken = answers[`POST ${AT}/${ID}/draft`] as (asked: Asked) => unknown
  const page = await show({
    '/api/start': levels,
    [`POST ${AT}/${ID}/draft`]: (asked: Asked) => (status === 'archived' ? refused(403, 'TENANT_ARCHIVED', 'tenant acme is archived', 'toft tenant unarchive acme') : taken(asked)),
  })
  await type(page, ' More.')
  status = 'archived' // in another tab, before the first draft
  await later(2500)
  const box = page.the('.unkept', 'not in the document yet')
  expect(box.textContent).toContain('tenant acme is archived')
  expect(box.textContent).toContain('sent again by itself until it is')
  expect(page.the('.save-line', '').textContent).toContain('what you typed is only on this page')
  expect(editor(page).state.doc.toString()).toBe(`${TEXT.replace('\r\n', '\n')} More.`)
  await page.click(page.link('Knowledge base'))
  expect(page.the('.not-answered', '').textContent).toContain('does not have what was typed last: tenant acme is archived')
  status = 'active'
  await later(15_500)
  expect(now.text).toBe(`${TEXT} More.`)
  expect([page.all('.not-answered').length, keepers.size]).toEqual([0, 0])
})

it.each([['another level', 'Alt+3'], ['Global', 'Alt+0']])('is not named above the page of %s while what was typed is not kept', async (_, keys) => {
  const page = await show({ [`POST ${AT}/${ID}/draft`]: refused(503, 'LEVEL_BUSY', 'something else writes “Orders”', 'Close “Orders” there.') })
  await type(page, ' More.')
  await later(2500)
  await page.press(keys)
  const above = () => page.the('.not-answered', '').textContent ?? ''
  expect(above()).toContain('In acme: a document does not have what was typed last.')
  expect(above()).toContain('A page of acme says why here.')
  for (const name of [DOCS.document.title, 'Orders']) expect(above()).not.toContain(name)
  await page.press('Alt+1') // Personal: another one again
  expect(above()).toContain('In acme: a document')
})

it('can be written in no more once it can’t be changed, and again when it can', async () => {
  const page = await show()
  const { state: { readOnly } } = editor(page)
  now = { ...now, status: 'trashed', restore_by: '2027-01-21T14:00:00.000+00:00' } // by another page
  await later(5500)
  expect([readOnly, editor(page).state.readOnly]).toEqual([false, true])
  expect(page.text).toContain('Read-only here')
  await type(page, '!')
  expect(editor(page).state.doc.toString()).not.toContain('!')
  now = { ...now, status: 'active', restore_by: null }
  await later(5500)
  await type(page, '!')
  await later(2500)
  expect(now.text).toBe(`${TEXT}!`)
})

it('asks for a document no more once its page is left, also when something is undone', async () => {
  const page = await show({ [`POST ${AT}/${ID}/archive`]: leaves({ status: 'archived' }) })
  await page.press('Alt+U')
  await page.click(page.button('Archive'))
  await page.click(page.link('Knowledge base'))
  const asked = page.of(ID).length
  await page.press('Alt+Z')
  await later(20_000)
  expect(now.status).toBe('active')
  expect(page.of(ID).length).toBe(asked)
})

it('opens no editor on a page that was left before it came', async () => {
  const box = document.createElement('div')
  const keeper = { text: () => TEXT, attach: vi.fn(), leave: vi.fn() } as unknown as Keeper
  const app = createApp(EditorBox, { keeper, title: 'T', readOnly: false, first: false }).use(newRouter())
  app.mount(box)
  app.unmount()
  await import('../src/editor/editor')
  await new Promise((ok) => { setTimeout(ok, 50) })
  // nor does it leave for another side that shows the text: the page itself does (`open.ts`)
  expect([vi.mocked(keeper.attach).mock.calls.length, vi.mocked(keeper.leave).mock.calls.length]).toEqual([0, 0])
})

/** What has the focus, as a person knows it. */
const focused = () => {
  const { activeElement: it } = document
  return it === document.body ? 'nothing' : it?.getAttribute('aria-label') ?? it?.textContent?.replace(/\s+/g, ' ').trim()
}

it('takes the keys of its menu while that is shut', async () => {
  const page = await show({
    [`POST ${AT}/${ID}/delete`]: () => { now = { ...now, status: 'trashed', restore_by: '2027-01-21T14:00:00.000+00:00' }; return {} },
  })
  expect(page.button('More').getAttribute('aria-expanded')).toBe('false')
  await page.press('F2')
  expect(focused()).toBe('Its title')
  await page.press('Escape')
  await page.press('Delete')
  expect(now.status).toBe('trashed')
})

it('keeps the keyboard where the work goes on', async () => {
  const page = await show({
    [`POST ${AT}/${ID}/rename`]: {},
    [`POST ${AT}/${ID}/delete`]: () => { now = { ...now, status: 'trashed', restore_by: '2027-01-21T14:00:00.000+00:00' }; return {} },
    [`POST ${AT}/${ID}/restore`]: () => { now = { ...now, status: 'active', restore_by: null }; return {} },
    [`POST ${AT}/${ID}/draft`]: () => { now = { ...now, text: 'theirs', edit: 9 }; return Response.json(DOCS.stale, { status: 409 }) },
    [`POST ${AT}/${ID}/aside`]: () => ({ mine: 7, theirs: 8, edit: 9 }),
  })
  await page.press('Alt+U')
  await page.press('F2')
  expect(focused()).toBe('Its title')
  await page.press('Escape')
  expect(focused()).toMatch(/^More/)
  await page.press('Alt+U')
  await page.press('Escape')
  expect(focused()).toMatch(/^More/)
  await page.press('Alt+U')
  await page.press('Delete')
  expect(focused()).toMatch(/^Restore(?! under)/)
  await later(500)
  await page.press('Alt+W')
  expect(focused()).toMatch(/^More/)
  await later(500)
  await page.press('Alt+U')
  await page.press('Delete')
  await later(500)
  await page.click(page.button('Restore under another title'))
  await page.press('Enter', page.the('input', 'Another title for it'))
  expect(focused()).toMatch(/^More/)
  await type(page, ' mine')
  await later(2500)
  const chosen = page.button('Go on with the other')
  chosen.focus()
  await page.click(chosen)
  expect(document.activeElement?.className).toBe('editor')
})

it('says nothing of a change that was made here, nor of its Undo', async () => {
  const page = await show({ [`POST ${AT}/${ID}/kind`]: ({ body }: Asked) => {
    const { kind } = body as { kind: string }
    const was = now.kind
    now = { ...now, kind, text: `the template of ${kind}`, edit: now.edit + 1 }
    return { ...DOCS.kinded, was, edit: now.edit, ...undoneBy(() => { now = { ...now, kind: was, text: `the template of ${was}`, edit: now.edit + 1 }; return {} }) }
  } })
  await type(page, '!')
  await later(2500)
  await page.fill('Kind', 'idea')
  await page.press('Alt+K')
  expect(editor(page).state.doc.toString()).toBe('the template of idea')
  await page.press('Alt+Z')
  await later(6000)
  expect(editor(page).state.doc.toString()).toBe('the template of decision')
  expect(page.text).not.toContain('hanged elsewhere')
})

// A field that the level's own template added: its document may have it not set, or a word that the
// template lists no more. Neither is changed by looking, nor by setting another field.
describe('a field of the level’s own template', () => {
  const words = (choices: string[]) => ({ ...DOCS.words, kinds: DOCS.words.kinds.map((one) => (one.name === 'decision' ? { ...one, fields: [...one.fields, { name: 'outcome', help: 'What came of it.', choices, default: 'open', own: true }] } : one)) })
  const with_ = async (own: Record<string, string>, choices = ['open', 'kept', 'reversed']) => {
    const page = await show({
      [`${AT}/words`]: words(choices),
      [`${AT}/${ID}`]: () => ({ ...now, own_fields: own }),
      [`POST ${AT}/${ID}/fields`]: () => ({ ...DOCS.fielded, own_fields: { outcome: 'kept' }, ...undoneBy() }),
    })
    return { page, outcome: () => page.the('select[aria-label=Outcome]', '') as HTMLSelectElement }
  }
  const says = (one: HTMLSelectElement) => [one.selectedOptions[0]?.textContent, [...one.options].map((option) => option.textContent)]
  it('shows its value, and sets that one alone', async () => {
    const { page, outcome } = await with_({ outcome: 'open' })
    expect(says(outcome())).toEqual(['open', ['open', 'kept', 'reversed']])
    await page.fill('Outcome', 'kept')
    await page.press('Alt+K')
    expect(posted(page, 'fields')).toEqual([{ fields: { outcome: 'kept' } }])
  })
  it('is “not set” in a document that is older than the field, and stays so until it is set', async () => {
    const { page, outcome } = await with_({})
    expect(says(outcome())).toEqual(['not set', ['not set', 'open', 'kept', 'reversed']])
    await page.fill('Status', 'rejected')
    await page.press('Alt+K')
    expect(posted(page, 'fields')).toEqual([{ fields: { status: 'rejected' } }])
  })
  it('shows what another window set, and offers nothing to set', async () => {
    const page = await show({ [`${AT}/words`]: words(['open', 'kept']), [`${AT}/${ID}`]: () => ({ ...now, own_fields: { outcome: 'open' } }) })
    const outcome = () => says(page.the('select[aria-label=Outcome]', '') as HTMLSelectElement)[0]
    expect(outcome()).toBe('open')
    page.answers[`${AT}/${ID}`] = () => ({ ...now, own_fields: { outcome: 'kept' } })
    await later(30_000)
    expect(outcome()).toBe('kept')
    expect(page.all('button').some((one) => one.textContent?.includes('Set '))).toBe(false)
  })
  it('that the template has no more shows with its value, and can be cleared', async () => {
    const page = await show({
      [`${AT}/words`]: DOCS.words,
      [`${AT}/${ID}`]: () => ({ ...now, own_fields: { outcome: 'kept' } }),
      [`POST ${AT}/${ID}/fields`]: () => ({ ...DOCS.fielded, own_fields: {}, ...undoneBy() }),
    })
    const outcome = page.the('select', 'Outcome, no more in the template') as HTMLSelectElement
    expect(says(outcome)).toEqual(['kept', ['kept', 'not set']])
    expect(page.all('button').some((one) => one.textContent?.includes('Set '))).toBe(false)
    outcome.value = ''
    outcome.dispatchEvent(new Event('change'))
    await settled()
    expect(page.the('button', 'Set outcome to not set')).toBeTruthy()
    await page.press('Alt+K')
    expect(posted(page, 'fields')).toEqual([{ fields: { outcome: '' } }])
  })
  it('of a kind that is still asked for is not taken for one that is gone', async () => {
    const page = await show({ [`${AT}/words`]: () => new Promise(() => undefined), [`${AT}/${ID}`]: () => ({ ...now, own_fields: { outcome: 'kept' } }) })
    expect(page.text).not.toContain('no more in the template')
  })
  it('keeps a word that the template lists no more', async () => {
    const { page, outcome } = await with_({ outcome: 'reversed' }, ['open', 'kept'])
    expect(says(outcome())).toEqual(['reversed', ['reversed', 'open', 'kept']])
    expect(page.all('button').some((one) => one.textContent?.includes('Set '))).toBe(false)
  })
})

it('changes its title, kind, fields and place, each with its Undo', async () => {
  const left = { archive: 'archived', delete: 'trashed' }
  const page = await show({
    ...Object.fromEntries(Object.entries(left).map(([what, status]) => [`POST ${AT}/${ID}/${what}`, leaves({ status })])),
    [`POST ${AT}/${ID}/rename`]: ({ body }: Asked) => leaves({ title: (body as { to: string }).to })(),
    [`POST ${AT}/${ID}/fields`]: ({ body }: Asked) => leaves({ fields: { ...now.fields, ...(body as { fields: object }).fields } })(),
    [`POST ${AT}/${ID}/kind`]: ({ body }: Asked) => ({ ...DOCS.kinded, was: 'decision', edit: 5, ...leaves(body as object)() }),
  })
  const rest = () => later(500) // two quick presses are one
  await page.press('Alt+U')
  await page.press('F2')
  await page.fill('Its title', 'Kept')
  await page.press('Enter')
  await page.press('Alt+Z')
  expect([posted(page, 'rename'), now.title]).toEqual([[{ to: 'Kept' }], 'Keep <b>orders</b>'])
  await rest()
  await type(page, '!') // not sent yet: it is kept before the kind changes
  await page.fill('Kind', 'idea')
  await page.press('Alt+K')
  expect(page.asked.filter(({ path }) => /(draft|kind)$/.test(path)).map(({ path }) => path.split('/').at(-1))).toEqual(['draft', 'kind'])
  await page.press('Alt+Z')
  expect([posted(page, 'kind'), now.kind]).toEqual([[{ kind: 'idea' }], 'decision'])
  await rest()
  await page.fill('Status', 'rejected')
  await page.press('Alt+K')
  await page.press('Alt+Z')
  expect([posted(page, 'fields'), now.fields.status]).toEqual([[{ fields: { status: 'rejected' } }], 'accepted'])
  await rest()
  await page.press('Alt+U')
  await page.click(page.button('Archive'))
  expect(now.status).toBe('archived')
  await page.press('Alt+Z')
  expect(now.status).toBe('active')
  await rest()
  await page.press('Alt+U')
  await page.press('Delete')
  expect(now.status).toBe('trashed')
  await page.press('Alt+Z')
  expect(now.status).toBe('active')
})

describe('the sections of its template that it has not', () => {
  const SECTIONS = `POST ${AT}/${ID}/add_sections`
  const has = (text: string) => { now = { ...now, text, edit: now.edit + 1, latest: now.latest + 1, draft: false } }
  /** Those that a dry run lists; any other call adds them. */
  const lists = (more: Partial<typeof DOCS.missing> = {}) => ({ body }: Asked) => {
    const { dry_run, sections } = body as { dry_run?: boolean; sections: string[] }
    if (dry_run) return { ...DOCS.missing, ...more }
    const was = now.text ?? ''
    has(`${was}\n\n## Example\n`)
    return { ...DOCS.sections_added, added: sections.length, ...undoneBy(() => { has(was); return {} }) }
  }
  const boxes = (page: ShownPage) => page.all<HTMLInputElement>('dialog input').map(({ checked }) => checked)
  async function opened(more: Answers = {}): Promise<ShownPage> {
    const page = await show({ [SECTIONS]: lists(), ...more })
    await page.press('Alt+U')
    await page.click(page.button('Add missing sections…'))
    return page
  }

  it('are listed once what was typed is kept, and only those that are ticked are put in, with an Undo', async () => {
    const page = await show({ [SECTIONS]: lists() })
    await type(page, ' More')
    await page.press('Alt+U')
    await page.click(page.button('Add missing sections…'))
    expect(page.asked.filter(({ path }) => /(draft|add_sections)$/.test(path)).map(({ path }) => path.split('/').at(-1))).toEqual(['draft', 'add_sections'])
    expect(page.all('dialog label').map((one) => one.textContent?.replace(/\s+/g, ' ').trim())).toEqual([
      'How it works after “What it is” · it was here before: renamed, or taken out', 'Example after “What it is”', 'See also after “What it is”',
    ])
    expect(boxes(page)).toEqual([false, true, true]) // what was renamed is not wanted twice
    await page.click(page.all('dialog input')[0] as HTMLElement)
    await page.click(page.all('dialog input')[2] as HTMLElement)
    expect(boxes(page)).toEqual([true, true, false])
    const was = now.text
    await later(500)
    await page.press('Ctrl+Enter')
    expect(posted(page, 'add_sections')).toEqual([{ dry_run: true }, { sections: ['How it works', 'Example'] }])
    expect([page.all('dialog').length, editor(page).state.doc.toString()]).toEqual([0, `${was.replace('\r', '')}\n\n## Example\n`])
    expect(page.text).toContain('Added 2 sections to “Keep <b>orders</b>” (docs.add_sections).')
    expect(page.text).not.toContain('was changed elsewhere')
    await page.press('Alt+Z')
    expect(editor(page).state.doc.toString()).toBe(was.replace('\r', ''))
  })

  it('are put into the text as it is by then: what was typed while they are listed is kept first', async () => {
    const page = await opened()
    await later(500)
    await type(page, ' Later')
    await page.press('Ctrl+Enter')
    expect(page.asked.filter(({ path }) => /(draft|add_sections)$/.test(path)).map(({ path }) => path.split('/').at(-1))).toEqual(['add_sections', 'draft', 'add_sections'])
    expect(editor(page).state.doc.toString()).toBe(`${TEXT.replace('\r', '')} Later\n\n## Example\n`)
  })

  it('are nothing to add when none is missing, or none is ticked', async () => {
    const page = await opened({ [SECTIONS]: lists({ missing: [], added: 0, changed: false }) })
    expect(page.the('dialog', 'Nothing is missing').textContent).toContain('the concept template')
    expect(page.all('dialog button').map((one) => one.textContent?.trim())).toEqual(['CloseEsc'])
    await page.press('Escape')
    page.answers[SECTIONS] = lists()
    await page.press('Alt+U')
    await page.click(page.button('Add missing sections…'))
    for (const box of page.all('dialog input').slice(1)) await page.click(box)
    await later(500)
    await page.press('Ctrl+Enter')
    expect(posted(page, 'add_sections')).toEqual([{ dry_run: true }, { dry_run: true }])
    expect(page.button('Add them').getAttribute('aria-disabled')).toBe('true')
  })

  it('stay a list with the reason when they can’t be added, or not be listed', async () => {
    const why = refused(409, 'SECTIONS_NOT_ADDED', 'line 3 of the text starts a code block that nothing closes', 'Close it.')
    const page = await opened({ [SECTIONS]: (asked: Asked) => ((asked.body as { dry_run?: boolean }).dry_run ? DOCS.missing : why) })
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.the('dialog', 'Add missing').textContent).toContain('line 3 of the text starts a code block')
    expect(boxes(page)).toEqual([false, true, true])
    expect(posted(page, 'add_sections')).toEqual([{ dry_run: true }, { sections: ['Example', 'See also'] }, { dry_run: true }]) // the text may be another by now
    await page.press('Escape')
    await later(500)
    page.answers[SECTIONS] = refused(500, 'CATALOG_BUSY', 'the catalog is busy', 'Try again.')
    await page.press('Alt+U')
    await page.click(page.button('Add missing sections…'))
    expect(page.the('dialog', 'Add missing').textContent).toContain('the catalog is busy')
  })
})

it('copies the address of its page, by its key and from the menu, whatever is typed in it', async () => {
  const copied: string[] = []
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: async (text: string) => void copied.push(text) } })
  const page = await open(`/l/acme/documents/${ID}`, served())
  await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
  await page.press('Alt+C')
  await page.press('Alt+U')
  await page.click(page.button('Copy link'))
  expect(copied).toEqual(Array.from({ length: 2 }, () => `${location.origin}/l/acme/documents/${ID}`))
  expect(page.text).toContain('Copied the link to it.')
})

describe('a line of its checklist that becomes a task', () => {
  const TASK = `POST ${AT}/${ID}/make_task`
  const LIST = '## Steps\r\n\n- [ ] Ask the DBA fri\n- [x] Read it\nNo box\n'
  const LINK = ' [[task:Ask the DBA|task]]'
  const makes = ({ body }: Asked) => {
    const { says } = body as { says: string }
    const was = now.text
    const has = (text: string) => { now = { ...now, text, edit: now.edit + 1, latest: now.latest + 1, draft: false } }
    has(was.replace(says, says + LINK))
    return { ...REAL.in_text.task_made, task_title: 'Ask the DBA', due: null, ...undoneBy(() => { has(was); return {} }) }
  }
  async function shown(more: Answers = {}, text = LIST): Promise<ShownPage> {
    const answers = served({ [TASK]: makes, ...more })
    now = { ...now, text }
    const page = await open(`/l/acme/documents/${ID}`, answers)
    await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
    return page
  }
  const goTo = (page: ShownPage, words: string) => { editor(page).dispatch({ selection: { anchor: editor(page).state.doc.toString().indexOf(words) } }) }
  async function key(page: ShownPage): Promise<void> {
    editor(page).contentDOM.dispatchEvent(new KeyboardEvent('keydown', { key: '>', keyCode: 190, ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true }))
    await settled()
  }

  it('is made by its key alone, once what was typed is kept, and links to it; an Undo takes both back', async () => {
    const page = await shown()
    await type(page, 'More')
    goTo(page, 'the DBA')
    expect(posted(page, 'make_task')).toEqual([]) // to be in the line makes none
    await key(page)
    expect(page.asked.filter(({ path }) => /(draft|make_task)$/.test(path)).map(({ path }) => path.split('/').at(-1))).toEqual(['draft', 'make_task'])
    expect(posted(page, 'make_task')).toEqual([{ line: 3, says: '- [ ] Ask the DBA fri' }])
    expect(editor(page).state.doc.toString()).toBe(`## Steps\n\n- [ ] Ask the DBA fri${LINK}\n- [x] Read it\nNo box\nMore`)
    expect(editor(page).state.sliceDoc(editor(page).state.selection.main.head)).toMatch(/^the DBA fri/)
    expect(page.text).toContain('Made the task “Ask the DBA” (docs.make_task).')
    expect(page.text).not.toContain('was changed elsewhere')
    await page.press('Alt+Z')
    expect(editor(page).state.doc.toString()).toBe(`${LIST.replace('\r', '')}More`)
  })

  const undoes = (page: ShownPage) => page.asked.filter(({ path }) => /\/undo$/.test(path)).length
  const ctrlZ = (page: ShownPage) => { editor(page).contentDOM.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', keyCode: 90, ctrlKey: true, bubbles: true, cancelable: true })) }

  it('goes back by Ctrl+Z in the text straight after, and no word that was typed before it', async () => {
    const page = await shown()
    editor(page).focus()
    await type(page, 'More')
    goTo(page, 'the DBA')
    await key(page)
    expect(page.button('Undo').querySelector('.keys:not(.focused)')).toBeNull() // Ctrl+Z is the text's own there, once something is typed
    ctrlZ(page)
    await settled()
    expect(undoes(page)).toBe(1)
    expect(editor(page).state.doc.toString()).toBe(`${LIST.replace('\r', '')}More`)
    // from here on it is the text's own, and brings no link back
    ctrlZ(page)
    await settled()
    expect(undoes(page)).toBe(1)
    expect(editor(page).state.doc.toString()).toBe(LIST.replace('\r', ''))
    expect(redo(editor(page))).toBe(true)
    expect(editor(page).state.doc.toString()).toBe(`${LIST.replace('\r', '')}More`)
  })

  it('goes back by Ctrl+Z while it is being made, too', async () => {
    let answered = () => {}
    const page = await shown({ [TASK]: async (asked: Asked) => { await new Promise<void>((done) => { answered = done }); return makes(asked) } })
    goTo(page, 'the DBA')
    await key(page)
    ctrlZ(page)
    answered()
    await vi.waitFor(async () => { await settled(); expect(undoes(page)).toBe(1) })
    expect(editor(page).state.doc.toString()).toBe(LIST.replace('\r', ''))
  })

  it('leaves Ctrl+Z to the text once something was typed, or the task went back by the notice', async () => {
    const page = await shown()
    goTo(page, 'the DBA')
    await key(page)
    await type(page, 'More')
    ctrlZ(page)
    await settled()
    expect(undoes(page)).toBe(0)
    expect(editor(page).state.doc.toString()).not.toContain('More')
    await page.press('Alt+Z')
    expect(undoes(page)).toBe(1)
    ctrlZ(page)
    await settled()
    expect(undoes(page)).toBe(1)
  })

  /** Its text, with `More` typed before the task was asked for: the step that is the text's own to take back. */
  async function asked(more: Answers = {}): Promise<ShownPage> {
    const page = await shown(more)
    await type(page, 'More')
    goTo(page, 'the DBA')
    await key(page)
    return page
  }
  const hasMore = (page: ShownPage) => editor(page).state.doc.toString().includes('More')
  /** An answer that waits until it is told to come. */
  function waits(answer: (asked: Asked) => unknown): [Answers[string], come: () => void] {
    let come = () => {}
    return [async (asked: Asked) => { await new Promise<void>((done) => { come = done }); return answer(asked) }, () => { come() }]
  }

  it('goes back by the first Ctrl+Z alone: a second one is the text’s own at once', async () => {
    const page = await asked()
    ctrlZ(page)
    expect(hasMore(page)).toBe(true)
    ctrlZ(page)
    expect(hasMore(page)).toBe(false)
    await settled()
    expect(undoes(page)).toBe(1)
  })

  it('leaves Ctrl+Z to the text once Undo in the notice took it back, with nothing typed since', async () => {
    const page = await asked()
    await page.press('Alt+Z')
    expect([undoes(page), hasMore(page)]).toEqual([1, true])
    ctrlZ(page)
    await settled()
    expect([undoes(page), hasMore(page)]).toEqual([1, false])
  })

  it('leaves Ctrl+Z to the text once it was refused', async () => {
    const page = await asked({ [TASK]: refused(409, 'TASK_TITLE_TAKEN', 'another task has that title', 'Say what is another.') })
    ctrlZ(page)
    expect(hasMore(page)).toBe(false)
  })

  it('is one task when its key is pressed twice, and Ctrl+Z still takes that back', async () => {
    const [answer, come] = waits(makes)
    const page = await asked({ [TASK]: answer })
    await key(page)
    ctrlZ(page)
    come()
    await vi.waitFor(async () => { await settled(); expect(undoes(page)).toBe(1) })
    expect(posted(page, 'make_task')).toHaveLength(1)
    expect(hasMore(page)).toBe(true)
  })

  it('leaves Ctrl+Z to a text that was begun anew, as what was here was let go', async () => {
    const page = await asked()
    expect(posted(page, 'make_task')).toHaveLength(1)
    page.answers[`POST ${AT}/${ID}/save`] = () => Promise.reject<Response>(new TypeError('Failed to fetch'))
    await page.press('Ctrl+S')
    await page.click(page.button('Let it go…'))
    await later(500)
    await page.click(page.the('dialog button.danger, dialog button.danger-main', 'Let it go'))
    await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
    await type(page, 'Anew')
    ctrlZ(page)
    await settled()
    expect(undoes(page)).toBe(0)
    expect(editor(page).state.doc.toString()).not.toContain('Anew')
  })

  it('is no news from elsewhere when it goes back while more is typed', async () => {
    let isBack = false
    const page = await shown({
      [TASK]: (one: Asked) => ({ ...makes(one), edit: now.edit, ...undoneBy(() => { isBack = true; now = { ...now, text: LIST, edit: now.edit + 1 }; return { edit: now.edit } }) }),
      [`POST ${AT}/${ID}/draft`]: ({ body }: Asked) => { // as `docs.draft` does: without the link that was taken out since
        const { text } = body as { text: string }
        now = { ...now, text: isBack ? text.replace(LINK, '') : text, edit: now.edit + 1, draft: true }
        return { ...DOCS.drafted, edit: now.edit, draft: true, draft_at: null, latest: now.latest, ...(now.text === text ? {} : { text: now.text }) }
      },
    })
    goTo(page, 'the DBA')
    await key(page)
    await type(page, 'More')
    await page.press('Alt+Z')
    await vi.waitFor(async () => { await later(500); expect(editor(page).state.doc.toString()).toBe(`${LIST.replace('\r', '')}More`) }, { timeout: 5000 })
    expect(noticed(page)).toContain('Undone: Made the task “Ask the DBA”')
    expect(noticed(page)).not.toContain('elsewhere')
  })

  it('says what stays of it after an Undo', async () => {
    const stays = 'a link to the task stays in the text, and leads nowhere now'
    const page = await shown({ [TASK]: (asked: Asked) => ({ ...makes(asked), ...undoneBy(() => ({ note: stays })) }) })
    goTo(page, 'the DBA')
    await key(page)
    await page.press('Alt+Z')
    expect(page.text).toContain(stays)
  })

  it('has its link before what is typed next at the end of the line', async () => {
    const page = await shown()
    const at = editor(page).state.doc.toString().indexOf(' fri') + 4
    editor(page).dispatch({ selection: { anchor: at } })
    await key(page)
    editor(page).dispatch(editor(page).state.replaceSelection(' and Bo'))
    expect(editor(page).state.doc.toString()).toContain(`- [ ] Ask the DBA fri and Bo${LINK}\n`)
  })

  it('is said as made here, and keeps its Undo, when the line is typed on meanwhile', async () => {
    let answered = () => {}
    const merged = ({ body }: Asked) => { // as `docs.draft` does: the link goes behind the line as it is by now
      const { text } = body as { text: string }
      now = { ...now, text: text.replace(/(- \[ \] Ask the DBA fri.*?)(?: \[\[task:.*)?$/m, `$1${LINK}`), edit: now.edit + 1, draft: true }
      return { ...DOCS.drafted, edit: now.edit, draft: true, draft_at: null, latest: now.latest, ...(now.text === text ? {} : { text: now.text }) }
    }
    const page = await shown({
      [TASK]: async (asked: Asked) => { await new Promise<void>((done) => { answered = done }); return { ...makes(asked), edit: now.edit } },
      [`POST ${AT}/${ID}/draft`]: merged,
    })
    editor(page).dispatch({ selection: { anchor: editor(page).state.doc.toString().indexOf(' fri') + 4 } })
    await key(page)
    editor(page).dispatch(editor(page).state.replaceSelection(' and Bo'))
    answered()
    await vi.waitFor(async () => { await settled(); expect(editor(page).state.doc.toString()).toContain(`fri and Bo${LINK}`) }, { timeout: 5000 })
    expect(page.text).toContain('Made the task “Ask the DBA”')
    expect(page.text).not.toContain('elsewhere')
    expect(page.button('Undo')).toBeTruthy()
  })

  it('is said with its day, as the server read it', async () => {
    const page = await shown({ [TASK]: REAL.in_text.task_made })
    goTo(page, 'the DBA')
    await key(page)
    expect(page.text).toMatch(/Made the task “Count the folders”, due [A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2}.* \(docs\.make_task\)\./)
  })

  it('is one that is to do: any other says why, and nothing is asked', async () => {
    const page = await shown()
    for (const words of ['Steps', 'Read it', 'No box']) {
      hide()
      goTo(page, words)
      await key(page)
      expect(noticed(page)).toContain('The cursor is in no line that can become a task')
    }
    expect(posted(page, 'make_task')).toEqual([])
  })

  it('is made from the menu too, of the line that the cursor was in', async () => {
    const page = await shown()
    goTo(page, 'the DBA')
    await page.press('Alt+U')
    await page.click(page.button('Make a task of the line'))
    expect(posted(page, 'make_task')).toEqual([{ line: 3, says: '- [ ] Ask the DBA fri' }])
    await later(1000)
    // the menu is there from the start: it has the line of now each time it opens, and no earlier one
    editor(page).dispatch({ changes: { from: editor(page).state.doc.length, insert: '- [ ] Tell Bo' } })
    goTo(page, 'Tell Bo')
    await page.press('Alt+U')
    await page.click(page.button('Make a task of the line'))
    expect(posted(page, 'make_task').at(-1)).toEqual({ line: 6, says: '- [ ] Tell Bo' })
    await later(1000) // nothing is being made by then: that would be a reason, too
    goTo(page, 'No box')
    await page.press('Alt+U')
    const entry = page.button('Make a task of the line')
    expect(entry.getAttribute('aria-disabled')).toBe('true')
    expect(entry.textContent).toContain('The cursor is in no line that can become a task')
    await page.click(entry)
    expect(posted(page, 'make_task')).toHaveLength(2)
  })

  it('is refused with the way out, and the text stays', async () => {
    const page = await shown({ [TASK]: refused(409, 'TASK_TITLE_TAKEN', 'another task has that title', 'Say in the line what is another this time.') })
    goTo(page, 'the DBA')
    await key(page)
    expect(page.text).toContain('another task has that title')
    expect(page.text).toContain('Say in the line what is another this time.')
    expect(editor(page).state.doc.toString()).toBe(LIST.replace('\r', ''))
  })

  it('is none of a document that is read-only', async () => {
    const page = await shown()
    now = { ...now, status: 'trashed', restore_by: '2027-01-21T14:00:00.000+00:00' }
    await later(5500)
    goTo(page, 'the DBA')
    await key(page)
    expect(posted(page, 'make_task')).toEqual([])
  })
})

it('shows what the kind of a document has as fields of a form over the text, and none of it in the text', async () => {
  const page = await show({ [`POST ${AT}/${ID}/fields`]: ({ body }: Asked) => leaves({ fields: { ...now.fields, ...(body as { fields: object }).fields } })() })
  const status = page.the('label', 'Status').querySelector('select')
  expect([status?.value, [...status?.options ?? []].map(({ value }) => value)]).toEqual(['accepted', DOCS.words.kinds.find(({ name }) => name === 'decision')?.fields[0]?.choices])
  const box = page.all('.editor')[0] as HTMLElement
  expect(status && box.compareDocumentPosition(status) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy()
  await page.fill('Status', 'superseded')
  expect(posted(page, 'fields')).toEqual([]) // picked, and not set yet
  await page.press('Alt+K')
  expect([posted(page, 'fields'), page.the('label', 'Status').querySelector('select')?.value]).toEqual([[{ fields: { status: 'superseded' } }], 'superseded'])
  await later(6000)
  expect([editor(page).state.doc.toString(), now.text]).toEqual([TEXT.replace('\r', ''), TEXT])
  expect([posted(page, 'draft'), box.shadowRoot?.textContent?.includes('superseded')]).toEqual([[], false])
})

it('compares two versions, only the lines that changed, and brings the older one back', async () => {
  const page = await show()
  await page.press('Alt+S')
  const box = (version: number) => page.the('.version input', `Version ${version}`)
  await page.click(box(5))
  await page.click(box(3))
  await page.click(box(2)) // the third takes the place of the first
  await page.press('Alt+W')
  expect(page.of('/diff')[0]?.query).toEqual({ a: '2', b: '3', context: '0' })
  expect(page.all('.diff > *').map((line) => line.textContent)).toEqual([
    'Line 1', '−removed: # Keep', '+added: # KeepCR', 'Line 3', '−removed: For five years.', '+added: For seven years.no newline',
  ])
  expect(page.the('dialog', 'Version 2').textContent).toContain('differ only in how they end')
  await page.press('Alt+W')
  expect(posted(page, 'save')).toEqual([{ from_version: 2 }])
  expect(editor(page).state.doc.toString()).toBe('the text of 2\n')
  expect(page.text).not.toContain('was changed elsewhere')
  await page.press('Alt+Z')
  expect(editor(page).state.doc.toString()).toBe('the text of 5\n')
})

it('shows personal’s read-only in a tenant', async () => {
  const id = 'personal:P'
  const page = await show({ [`${AT}/${encodeURIComponent(id)}`]: { ...DOCS.document, id, level: 'personal', title: 'personal:Slowly changing', read_only: true }, [`${AT}/${encodeURIComponent(id)}/versions`]: DOCS.versions }, id)
  expect(page.text).toContain('Personal · read-only in acme.')
  expect(page.the('h1', 'Slowly changing').textContent).toBe('Slowly changing')
  expect(editor(page).state.readOnly).toBe(true)
  expect(page.button('Save version').getAttribute('aria-disabled')).toBe('true')
  expect(page.link('Open in Personal').getAttribute('href')).toBe('/l/personal/documents/P')
})

it('shows one in the trash, which can be read and brought back under another title', async () => {
  const page = await show({ [`${AT}/${OLD}`]: DOCS.trashed, [`${AT}/${OLD}/versions`]: DOCS.versions, [`POST ${AT}/${OLD}/restore`]: {} }, OLD)
  expect(page.text).toMatch(/In the trash\. It can be restored until 21 Jan \d\d:\d\d, with its text/)
  expect(editor(page).state.readOnly).toBe(true)
  await page.click(page.button('Restore under another title'))
  await page.fill('Another title for it', 'New plan')
  await page.press('Enter')
  expect(page.of(`${OLD}/restore`, 'POST').map(({ body }) => body)).toEqual([{ as_: 'New plan' }])
})

it('says so when it is gone, and still shows what was typed and not kept', async () => {
  const gone = refused(404, 'DOCUMENT_NOT_FOUND', 'there is no such document', 'See toft docs list.')
  let isGone = false
  const page = await show({ [`${AT}/${ID}`]: ({ query }: Asked) => (isGone ? gone : query.unless_edit ? { ...now, text: null } : now), [`POST ${AT}/${ID}/draft`]: () => gone })
  isGone = true
  await type(page, ' More.')
  await later(6000)
  expect(page.text).toContain('This document is not here any more')
  expect(page.the('.unkept', 'there is no such document')).toBeTruthy()
  expect(editor(page).state.doc.toString()).toContain('More.')
})

it('puts no text of a document in an address, the history, or the notices', async () => {
  const page = await show()
  await type(page, ' MARKER77')
  await later(70_000)
  await page.click(page.link('Knowledge base'))
  expect(page.asked.map(({ path, query }) => path + JSON.stringify(query)).join()).not.toContain('MARKER77')
  expect(JSON.stringify([window.history.state, window.location.href])).not.toContain('MARKER77')
  expect(page.shown).not.toContain('MARKER77')
})

it('opens the document that was changed last from the navigation, and documents from a search', async () => {
  const page = await open('/l/acme/documents', served())
  expect(window.location.pathname).toBe(`/l/acme/documents/${ID}`)
  await page.click(page.button('Links'))
  expect(page.the('section.card', 'From this')).toBeTruthy()
  await page.press('Alt+L') // Alt+L is the level's, up there
  expect(page.the('section[aria-label=Links]', '').textContent).toContain('Pick what it links to')
  close()
  const none = await open('/l/acme/documents', { '/api/levels/acme/documents': { documents: [], found: 0 } })
  expect([none.the('h1', '').textContent, none.text]).toEqual(['Document page', expect.stringContaining('No document to open yet')])
})
