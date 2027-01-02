// Screen 14, Templates: the list, and one template with its text, its fields and its versions. What is
// typed is a draft until Save; a save goes over no version that its writer has not seen, and nothing
// that was written goes without a way back.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { pageActs } from '../src/keys'
import { start } from '../src/levels'
import { hide, notice } from '../src/notices'
import { changesOf } from '../src/screens/templates/working'
import { aTemplate } from './addresses'
import { REAL } from './answers'
import { type Answers, type Asked, close, focused, later, level, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(close)
// happy-dom tells of a selection while it is being set, and an editor refuses that; a browser does afterwards
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)
const AT = '/api/levels/acme/templates'
const { templates: SAID } = REAL
const ONE = '/l/acme/templates/decision'
const DRAFT = 'docs.template_save:decision'
const ARCHIVED = { '/api/start': { ...START, levels: [level('personal', 1, null), level('acme', 2, 'blue', { status: 'archived' })] } }

/** The editor of the page, once it is there. */
async function editorOf(page: ShownPage): Promise<EditorView> {
  const found = () => EditorView.findFromDOM(page.all('.editor').at(-1)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); if (!found()) throw new Error(`no editor: ${page.text}`) }, { timeout: 5000 })
  return found() as EditorView
}
const textOf = async (page: ShownPage) => (await editorOf(page)).state.doc.toString()
async function write(page: ShownPage, insert: string, at?: number): Promise<void> {
  const editor = await editorOf(page)
  editor.dispatch({ changes: { from: at ?? editor.state.doc.length, insert }, userEvent: 'input.type' })
  await settled()
}
async function cursorAt(page: ShownPage, words: string): Promise<EditorView> {
  const editor = await editorOf(page)
  editor.dispatch({ selection: { anchor: editor.state.doc.toString().indexOf(words) } })
  editor.focus()
  return editor
}
const click = (page: ShownPage, name: string) => page.click(page.button(name))
/** Follow a link of the page to `href`. */
async function go(page: ShownPage, href: string): Promise<void> {
  await page.click(page.all('a[href]').find((one) => one.getAttribute('href') === href) as HTMLElement)
  await later(400)
}
const saves = (page: ShownPage) => page.of('/save', 'POST').map(({ body }) => Object.fromEntries(Object.entries(body as object).filter(([name]) => name !== 'draft')))
const show = async (more: Answers = {}, address = ONE) => { const page = await open(address, { ...aTemplate, ...more }); await editorOf(page); return page }
const unavailable = (page: ShownPage, name: string) => page.button(name).getAttribute('aria-disabled') === 'true'
const TEXT = SAID.page.text

describe('the list', () => {
  const list = (more: Answers = {}) => open('/l/acme/templates', { [AT]: SAID.list, ...more })
  it('says what a new one of each kind starts with, whose it is, and how many there are', async () => {
    const page = await list()
    const [row] = page.all('table[aria-label=Templates] tbody tr').filter((one) => one.dataset.row === 'decision')
    expect(row?.textContent).toContain('Why · What then · Later')
    expect(row?.textContent).toContain('fields: status, outcome · fills in the date, the title and the initiative')
    expect(row?.textContent).toContain('acme’s own')
    expect(row?.querySelector('a')?.getAttribute('href')).toBe(ONE)
    expect(page.text).toContain('2 of 20 are acme’s own; the rest are built in.') // the other one is a copy
  })
  it('says that all are built in, and marks what is typed and not saved', async () => {
    const page = await list({ [AT]: { ...SAID.builtin.list, templates: SAID.builtin.list.templates.map((one, at) => ({ ...one, draft: at === 0 })) } })
    expect(page.text).toContain('All 20 are built in.')
    expect(page.all('.template-unsaved')).toHaveLength(1)
  })
  it('of a tenant has Personal’s own under it, to read, and says which is copied', async () => {
    const page = await list()
    const rows = page.all('table[aria-label="Personal’s own templates"] tbody tr')
    expect(rows.map((one) => one.querySelector('a')?.getAttribute('href'))).toEqual(['/l/acme/templates/personal%3Adecision', '/l/acme/templates/personal%3Arunbook'])
    expect(rows[1]?.textContent).toContain('copied here')
    // the tenant has another of its own there: a copy would take its place
    expect(rows[0]?.querySelector('button')?.getAttribute('aria-disabled')).toBe('true')
    expect(rows[0]?.textContent).toContain('acme has its own already')
  })
  it('copies one of them, with an Undo, and stays', async () => {
    const page = await list({ [AT]: { ...SAID.list, personal: SAID.list.personal.map((one) => ({ ...one, here: null })) }, 'POST /api/levels/acme/use': () => ({ ...SAID.copy, ...undoneBy() }) })
    await click(page, 'Use here: runbook')
    expect(page.of('/use', 'POST').map(({ body }) => body)).toEqual([{ of: SAID.theirs.id }])
    expect(notice.value).toMatchObject({ text: 'Copied Personal’s runbook template into acme (tenant.use_here). New ones in acme start from the copy.', undo: expect.anything() as object })
    expect(location.pathname).toBe('/l/acme/templates')
  })
  it('of an archived tenant can be read, and nothing of it changed', async () => {
    const page = await list({ ...ARCHIVED, [AT]: { ...SAID.list, personal: SAID.list.personal.map((one) => ({ ...one, here: null })) } })
    expect(page.text).toContain('can be looked at, and not changed')
    expect(page.all('tbody button').every((one) => one.getAttribute('aria-disabled') === 'true')).toBe(true)
  })
  it('in Global counts, and names none', async () => {
    const page = await open('/global/templates', { '/api/levels/acme/templates/counts': { own: 2 } })
    expect(page.text).toContain('2 templates of its own')
    expect(page.text).not.toContain('decision')
    expect(page.of('/templates')).toHaveLength(0)
  })
})

it('says in Ctrl+K what each act of the page is of', async () => {
  const page = await show()
  await write(page, 'x')
  expect(pageActs().map(({ does }) => does)).toEqual(['Find in the text', 'Save the template', 'Into the text', 'Pin this page', 'Drop the changes', 'Add a section', 'Add a field…'])
})
describe('what is typed', () => {
  it('is no template before Save: it is kept as a draft, and the page says so', async () => {
    const page = await show()
    expect(unavailable(page, 'Save')).toBe(true)
    await write(page, '\nMore\n')
    await later(2500)
    expect(page.drafts.texts(DRAFT)).toEqual({ text: `${TEXT}\nMore\n` })
    expect(page.drafts.row(DRAFT).was).toMatchObject({ after: '2' })
    expect(page.all('.template-unsaved')).toHaveLength(1)
    expect(saves(page)).toEqual([])
  })
  it('is saved over the version it was typed over, and the rest stays as it is', async () => {
    const page = await show()
    await write(page, '\nMore\n')
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, text: `${TEXT}\nMore\n` }
    page.answers[`POST ${AT}/decision/save`] = () => ({ ...SAID.saved, version: 3, was: 2, ...undoneBy() })
    await page.press('Ctrl+S')
    await later(600)
    expect(saves(page)).toEqual([{ text: `${TEXT}\nMore\n`, after: 2 }])
    expect(notice.value?.text).toMatch(/^Saved acme’s decision template \(docs\.template_save\)\. New ones start from it/)
    expect([page.drafts.texts(DRAFT), await textOf(page), unavailable(page, 'Save')]).toEqual([null, `${TEXT}\nMore\n`, true])
  })
  it('comes back as the draft when the save is undone', async () => {
    const page = await show()
    await write(page, '\nMore\n')
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, text: `${TEXT}\nMore\n` }
    page.answers[`POST ${AT}/decision/save`] = () => ({ ...SAID.saved, version: 3, was: 2, ...undoneBy(() => { page.answers[`${AT}/decision`] = SAID.page; return {} }) })
    await page.press('Ctrl+S')
    await later(600)
    await page.press('Alt+Z')
    await later(600)
    expect([await textOf(page), page.drafts.texts(DRAFT)?.text]).toEqual([`${TEXT}\nMore\n`, `${TEXT}\nMore\n`])
  })
  it('never goes over a version that came meanwhile, unless its writer says so', async () => {
    const page = await show()
    await write(page, '\nMine\n')
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, text: '## Theirs\n' }
    await later(11_000)
    expect(page.text).toContain('The template was changed since you began.')
    expect(page.text).toContain('Version 3 is used now.')
    expect(await textOf(page)).toBe(`${TEXT}\nMine\n`) // it is still there
    await page.press('Ctrl+S')
    expect(saves(page)).toEqual([])
    await page.press('Alt+Y')
    await later(100)
    expect(saves(page)).toEqual([{ text: `${TEXT}\nMine\n`, after: 3 }])
  })
  it('says which fields of the other one go, before its writer goes over it', async () => {
    const page = await show()
    await page.press('Alt+F')
    await page.fill('Its name', 'mine')
    await page.fill('One of', 'x, y')
    await later(600)
    await page.press('Ctrl+Enter')
    const theirs = { name: 'theirs', help: 'What they say', choices: ['a', 'b'], default: 'b', own: true }
    const others = SAID.page.fields.map((one) => (one.own ? { ...one, choices: ['kept', 'gone'] } : one))
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, fields: [...others, theirs] }
    await later(11_000)
    const box = () => page.all('.error[role=alert]')[0]?.textContent ?? ''
    expect(box()).toContain('Yours has not its field theirs: a save over it takes that out.')
    expect(box()).toContain('Its field outcome is another one than yours.')
    expect(box()).toContain('theirs: a, b · starts as b · What they say')
    await click(page, 'Save mine over it')
    await later(100)
    expect(saves(page)).toEqual([expect.objectContaining({ fields: { mine: 'x|y', outcome: 'kept|dropped' }, drop: ['theirs'], after: 3 })])
  })
  it('says nothing of fields when only a text was typed: those stay as they are used', async () => {
    const page = await show()
    await write(page, 'x')
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, fields: [...SAID.page.fields, { name: 'theirs', help: '', choices: ['a', 'b'], default: 'a', own: true }] }
    await later(11_000)
    expect(page.text).toContain('The template was changed since you began.')
    expect(page.all('.error[role=alert]')[0]?.textContent).not.toContain('theirs')
    await page.press('Alt+Y')
    await later(100)
    expect(saves(page)).toEqual([{ text: `${TEXT}x`, after: 3 }])
  })
  it('stays where it is when a save is refused, with why', async () => {
    const page = await show({ [`POST ${AT}/decision/save`]: () => refused(409, 'TEMPLATE_CHANGED', SAID.changed.error.message, 'Read it.') })
    await write(page, '\nMore\n')
    await page.press('Ctrl+S')
    await later(300)
    expect(page.text).toContain('TEMPLATE_CHANGED')
    expect([await textOf(page), page.drafts.texts(DRAFT)?.text]).toEqual([`${TEXT}\nMore\n`, `${TEXT}\nMore\n`])
  })
  it('says why it is not saved in a notice when its page was left', async () => {
    let answer: (said: Response) => void = () => undefined
    const page = await show({ [AT]: SAID.list, [`POST ${AT}/decision/save`]: () => new Promise((ok) => { answer = ok }) })
    await write(page, 'x')
    await page.press('Ctrl+S')
    await go(page, '/l/acme/templates')
    answer(refused(409, 'LEVEL_BUSY', 'another process writes', 'Try again.'))
    await later(300)
    expect(notice.value?.text).toContain('Acme’s decision template was not saved: another process writes')
    expect(page.drafts.texts(DRAFT)).toEqual({ text: `${TEXT}x` })
  })
  it('says that it was saved after all, when the answer alone was lost', async () => {
    const page = await show({ [`POST ${AT}/decision/save`]: (asked: Asked) => {
      page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, text: `${TEXT}x` }
      page.drafts.after(asked, SAID.saved) // it is saved, and nobody hears of it
      return refused(503, 'CONSOLE_STOPPING', 'the console is stopping', 'Start it again.')
    } })
    await write(page, 'x')
    await page.press('Ctrl+S')
    await later(600)
    expect(notice.value?.text).toBe('Acme’s decision template was saved after all.')
    expect(page.text).not.toContain('CONSOLE_STOPPING')
    expect([page.text, page.all('.template-unsaved').length]).toEqual([expect.stringContaining('version 3'), 0])
  })
  it('is no draft any more once another page saved the same', async () => {
    const page = await show()
    await write(page, 'x')
    await later(2500)
    expect(page.drafts.texts(DRAFT)).toEqual({ text: `${TEXT}x` })
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, text: `${TEXT}x` }
    await later(11_000)
    expect([page.drafts.texts(DRAFT), page.all('.template-unsaved').length]).toEqual([null, 0])
  })
  it('says what the save takes away, until that is closed or another one is used', async () => {
    const warned = () => ({ ...SAID.warned, template: 'decision', version: 3, was: 2, ...undoneBy(() => { page.answers[`${AT}/decision`] = SAID.page; return {} }) })
    const page = await show({ [`POST ${AT}/decision/save`]: () => { page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, text: `${TEXT}x` }; return warned() } })
    const box = () => page.all('section.page .warnings')[0]?.textContent ?? ''
    await write(page, 'x')
    await page.press('Ctrl+S')
    await later(30_000)
    expect(box()).toContain('SECTION_USED')
    expect(box()).toContain('without “Log” the first line that is added makes that section again, at the end')
    await click(page, 'Close what the save said')
    expect([box(), focused()]).toEqual(['', expect.stringContaining('Save')])
    await write(page, 'y')
    await page.press('Ctrl+S')
    await later(600)
    expect(box()).toContain('SECTION_USED')
    await page.press('Alt+Z')
    await later(600)
    expect(box()).toBe('')
  })
  it('says it in the notice when its page was left', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await show({ [AT]: SAID.list, [`POST ${AT}/decision/save`]: () => new Promise((ok) => { answer = ok }) })
    await write(page, 'x')
    await page.press('Ctrl+S')
    await go(page, '/l/acme/templates')
    answer({ ...SAID.warned, ...undoneBy() })
    await later(300)
    expect(notice.value?.warnings?.map(({ code }) => code)).toEqual(['SECTION_USED'])
  })
  it('asks nothing while it is saved, and goes on asking after it, so another save shows', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await show({ [`POST ${AT}/decision/save`]: () => new Promise((ok) => { answer = ok }) })
    await write(page, 'x')
    const asks = () => page.of('/templates/decision', 'GET').length
    await page.press('Ctrl+S')
    const before = asks()
    await later(25_000)
    expect(asks()).toBe(before)
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, text: `${TEXT}x` }
    answer({ ...SAID.saved, version: 3, was: 2, ...undoneBy() })
    await later(600)
    expect(page.text).toContain('version 3')
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 4, text: '## Theirs\n' }
    await later(11_000)
    expect([await textOf(page), page.text]).toEqual(['## Theirs\n', expect.stringContaining('version 4')])
  })
  it('is another draft once more is typed while it is saved', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await show({ [`POST ${AT}/decision/save`]: () => new Promise((ok) => { answer = ok }) })
    await write(page, 'One\n')
    await page.press('Ctrl+S')
    await write(page, 'Two\n')
    page.answers[`${AT}/decision`] = { ...SAID.page, version: 3, text: `${TEXT}One\n` }
    answer({ ...SAID.saved, version: 3, was: 2, ...undoneBy() })
    await later(3000)
    expect(await textOf(page)).toBe(`${TEXT}One\nTwo\n`)
    expect([page.drafts.texts(DRAFT), page.drafts.row(DRAFT).was?.after]).toEqual([{ text: `${TEXT}One\nTwo\n` }, '3'])
    expect(page.text).not.toContain('changed since you began')
  })
  it('is dropped with an Undo, and the focus goes to what is left', async () => {
    const page = await show()
    await write(page, '\nMore\n')
    await later(2500)
    await click(page, 'Drop the changes')
    await later(100)
    expect([await textOf(page), page.drafts.texts(DRAFT), focused()]).toEqual([TEXT, null, expect.stringContaining('Save')])
    await page.press('Alt+Z')
    await later(300)
    expect(await textOf(page)).toBe(`${TEXT}\nMore\n`)
  })
  it('of another page shows here, when nothing is typed here', async () => {
    const page = await show()
    page.drafts.other({ text: '## Elsewhere\n' }, DRAFT, { after: '2', text: TEXT, fields: '[]' })
    await later(11_000)
    expect(await textOf(page)).toBe('## Elsewhere\n')
  })
})

describe('a text that can’t be a template', () => {
  it('with an unknown fill-in is not sent: the page says which and where, and writes the nearest', async () => {
    const page = await show()
    await write(page, 'by {{titel}}\n')
    await page.press('Ctrl+S')
    expect(page.text).toContain(`Line ${TEXT.split('\n').length}: “titel” is no fill-in. Nothing was saved.`)
    expect(page.text).toContain('The fill-ins are date, title and initiative.')
    expect(saves(page)).toEqual([])
    await page.press('Alt+Y')
    expect(await textOf(page)).toBe(`${TEXT}by {{title}}\n`)
    expect(page.text).not.toContain('is no fill-in')
  })
  it('with a section that has no name offers to take the line out', async () => {
    const page = await show()
    await write(page, '\n##\n')
    await page.press('Ctrl+S')
    expect(page.text).toContain('this section has no name. Nothing was saved.')
    await click(page, 'Take the line out')
    expect(await textOf(page)).toBe(`${TEXT}\n`)
  })
})

describe('its sections', () => {
  const heads = async (page: ShownPage) => (await textOf(page)).split('\n').filter((line) => line.startsWith('## ')).map((line) => line.slice(3))
  it('move with Alt and an arrow on their line, and Ctrl+Z takes one move back', async () => {
    const page = await show()
    const editor = await cursorAt(page, '## Later')
    await page.press('Alt+ArrowUp', editor.contentDOM)
    expect(await heads(page)).toEqual(['Why', 'Later', 'What then'])
    expect(editor.state.doc.lineAt(editor.state.selection.main.head).text).toBe('## Later')
    await page.press('Ctrl+Z', editor.contentDOM)
    expect(await textOf(page)).toBe(TEXT)
  })
  it('and on another line it moves the line, as in any text', async () => {
    const page = await show()
    const { contentDOM } = await cursorAt(page, 'for {{initiative}}')
    await page.press('Alt+ArrowDown', contentDOM)
    expect(await heads(page)).toEqual(['Why', 'What then', 'Later'])
    expect(await textOf(page)).not.toBe(TEXT)
  })
  it('move with their buttons, and not past the first and the last', async () => {
    const page = await show()
    await click(page, 'Move Why down')
    expect(await heads(page)).toEqual(['What then', 'Why', 'Later'])
    expect([unavailable(page, 'Move What then up'), unavailable(page, 'Move Later down')]).toEqual([true, true])
  })
  it('keep the focus on their button as they move, so that a second press moves them on', async () => {
    const page = await show()
    const press = async (name: string) => { page.button(name).focus(); await click(page, name) }
    const at = () => document.activeElement?.getAttribute('aria-label')
    await press('Move Why down')
    expect(at()).toBe('Move Why down')
    await page.click(document.activeElement as HTMLElement)
    expect([await heads(page), at()]).toEqual([['What then', 'Later', 'Why'], 'Move Why down'])
    await press('Move Why up')
    expect([await heads(page), at()]).toEqual([['What then', 'Why', 'Later'], 'Move Why up'])
  })
  it('that say the same are told apart as one of them moves', async () => {
    const page = await show({ [`${AT}/decision`]: { ...SAID.page, text: '## A\n\n1\n\n## A\n\n2\n\n## B\n' } })
    const [first] = page.all('button').filter((one) => one.getAttribute('aria-label') === 'Move A down')
    first?.focus()
    await page.click(first as HTMLElement)
    await page.click(document.activeElement as HTMLElement)
    expect(await textOf(page)).toBe('## A\n\n2\n\n## B\n\n## A\n\n1\n')
  })
  it('give the focus to the next one, or to the button that adds one, when they are taken out', async () => {
    const page = await show()
    const focusAfter = async (name: string) => { page.button(`Take out ${name}`).focus(); await click(page, `Take out ${name}`); return document.activeElement?.textContent }
    expect(await focusAfter('Why')).toMatch(/^What then/)
    expect(await focusAfter('Later')).toMatch(/^What then/)
    expect(await focusAfter('What then')).toContain('Add a section')
  })
  it('go with an Undo, that puts one back where it stood, also when more was typed since', async () => {
    const page = await show()
    await click(page, 'Take out What then')
    expect([await heads(page), notice.value?.text]).toEqual([['Why', 'Later'], 'Took out “What then”. Save to keep it so.'])
    expect(notice.value?.on(null)?.text).toMatch(/^In acme: the text of a template was changed, but not saved yet, /)
    await page.press('Alt+Z')
    expect(await textOf(page)).toBe(TEXT)
    await click(page, 'Take out What then')
    await write(page, 'typed since\n')
    await page.press('Alt+Z')
    expect(await heads(page)).toEqual(['Why', 'What then', 'Later'])
    expect(await textOf(page)).toContain('typed since')
  })
  it('come back into the draft when their page was left, and show once it is open again', async () => {
    const page = await show({ [AT]: SAID.list })
    await write(page, '\n## Mine\n\nNever saved.\n')
    await click(page, 'Take out Mine')
    await later(2500)
    expect(page.drafts.texts(DRAFT)).toBeNull()
    await go(page, '/l/acme/templates')
    await page.press('Ctrl+Z')
    await later(2500)
    expect(notice.value?.text).toContain('Undone: Took out “Mine”.')
    expect(page.drafts.texts(DRAFT)?.text).toBe(`${TEXT}\n## Mine\n\nNever saved.\n`)
    await go(page, ONE)
    expect(await textOf(page)).toContain('## Mine\n\nNever saved.\n')
  })
  it('come back into the page that was opened anew, beside what was typed on it', async () => {
    const page = await show({ [AT]: SAID.list })
    await write(page, '\n## Mine\n\nNever saved.\n')
    await click(page, 'Take out Mine')
    await go(page, '/l/acme/templates')
    await go(page, ONE)
    await write(page, 'typed since\n')
    await page.press('Alt+Z')
    await later(2500)
    for (const text of [await textOf(page), page.drafts.texts(DRAFT)?.text]) {
      expect(text).toContain('## Mine\n\nNever saved.\n')
      expect(text).toContain('typed since')
    }
  })
  it('stay out, as Undo says, once nothing can be changed there', async () => {
    const page = await show()
    await click(page, 'Take out What then')
    start.value = ARCHIVED['/api/start'] as unknown as typeof start.value
    await settled()
    await page.press('Alt+Z')
    await later(300)
    expect(notice.value).toMatchObject({ failed: true, hint: expect.stringContaining('acme is archived') as string })
  })
  it('get one more, with the cursor where its name goes', async () => {
    const page = await show()
    await page.press('Alt+S')
    const editor = await editorOf(page)
    expect(editor.state.doc.toString().endsWith('## Later\n\n## ')).toBe(true)
    expect(editor.state.selection.main.head).toBe(editor.state.doc.length)
  })
  it('a fill-in goes to the cursor', async () => {
    const page = await show()
    await cursorAt(page, '## Later')
    await click(page, 'date')
    expect(await textOf(page)).toContain('{{date}}## Later')
  })
})

describe('a new one, made now', () => {
  it('shows what is typed with everything filled in, and makes nothing', async () => {
    const page = await show({ '/api/levels/acme/initiatives/names': { initiatives: [{ id: 'I1', name: 'Billing', status: 'active', level: 'acme' }, { id: 'personal:I2', name: 'personal:Rust', status: 'active', level: 'personal' }] } })
    await page.fill('Try it with a title', 'Pay {{date}}')
    const shown = () => page.all('.template-new')[0]?.textContent ?? ''
    expect(shown()).toContain('Pay {{date}}')
    expect(shown()).toContain('<b>Tue 22 Dec 2026</b>, for no initiative')
    expect(page.all('option').map((one) => one.textContent)).toEqual(['none', 'Billing']) // none of Personal’s
    await page.fill('and an initiative', 'I1')
    expect(shown()).toContain('for Billing')
    expect(shown()).toContain('outcome: kept')
    expect(page.asked.filter(({ method, path }) => method === 'POST' && path.endsWith('/new'))).toEqual([])
  })
})

describe('its fields', () => {
  it('are added, and are what a save sends beside the text', async () => {
    const page = await show()
    await page.press('Alt+F')
    await page.fill('Its name', 'weight')
    await page.fill('One of', 'light, heavy')
    await page.fill('Starts as', 'heavy')
    await page.press('Ctrl+Enter')
    expect(notice.value?.text).toBe('Added the field weight. Save to keep it.')
    await page.press('Ctrl+S')
    await later(100)
    expect(saves(page)).toEqual([{ fields: { weight: 'light|heavy' }, starts: { weight: 'heavy' }, after: 2 }])
  })
  it('are changed where they stand, and start as they did', async () => {
    const field = { name: 'outcome', help: '', choices: ['kept', 'dropped'], default: 'dropped', own: true }
    const page = await show({ [`${AT}/decision`]: { ...SAID.page, fields: [...SAID.page.fields.filter(({ own }) => !own), field, { ...field, name: 'weight' }] } })
    await page.click(page.button('Edit…: outcome'))
    await page.fill('One of', 'kept, for now | dropped')
    await page.press('Ctrl+Enter')
    expect(page.all('.template-fields tbody tr').map((one) => one.querySelector('b')?.textContent)).toEqual(['status', 'outcome', 'weight'])
    await page.press('Ctrl+S')
    await later(100)
    expect(saves(page)).toEqual([{ fields: { outcome: 'kept, for now|dropped' }, starts: { outcome: 'dropped' }, after: 2 }])
  })
  it('go out with an Undo, and the built-in ones have no button', async () => {
    const page = await show()
    expect(page.all('.template-fields button').map((one) => one.getAttribute('aria-label') ?? one.textContent?.trim())).toHaveLength(2)
    await click(page, 'Take out the field outcome')
    expect(page.all('.template-fields tbody tr')).toHaveLength(1)
    await page.press('Alt+Z')
    expect(page.all('.template-fields tbody tr')).toHaveLength(2)
    await click(page, 'Take out the field outcome')
    await page.press('Ctrl+S')
    await later(100)
    expect(saves(page)).toEqual([{ drop: ['outcome'], after: 2 }])
  })
  it('come back alone: a field that another page typed meanwhile stays', async () => {
    const page = await show()
    const names = () => page.all('.template-fields tbody tr b').map((one) => one.textContent)
    await click(page, 'Take out the field outcome')
    await later(2500)
    const theirs = [{ name: 'theirs', help: '', choices: ['a', 'b'], default: 'a' }]
    page.drafts.other({ fields: JSON.stringify(theirs) }, DRAFT, page.drafts.row(DRAFT).was as Record<string, string>)
    await later(11_000)
    expect(names()).toEqual(['status', 'theirs'])
    hide() // the notice that has the way back to what was here before that
    await page.press('Alt+Z')
    expect(names()).toEqual(['status', 'outcome', 'theirs'])
  })
  const wordsOf = (page: ShownPage, name: string) =>
    page.all('.template-fields tbody tr').find((one) => one.querySelector('b')?.textContent === name)?.textContent
  async function haveOutcome(page: ShownPage, words: string): Promise<void> {
    await page.click(page.button('Edit…: outcome'))
    await page.fill('One of', words)
    await page.press('Ctrl+Enter')
    expect(wordsOf(page, 'outcome')).toContain(words.split(', ').at(-1))
  }
  it('go out again by the Undo of the change that added them, and none is said to change that was kept as it was', async () => {
    const page = await show()
    await page.click(page.button('Edit…: outcome'))
    await later(600) // a form that is complete as it opens takes no yes at once
    await page.press('Ctrl+Enter')
    expect([notice.value, unavailable(page, 'Save the template')]).toEqual([null, true])
    await page.press('Alt+F')
    await page.fill('Its name', 'weight')
    await page.fill('One of', 'light, heavy')
    await page.press('Ctrl+Enter')
    expect(wordsOf(page, 'weight')).toContain('light, heavy')
    await page.press('Alt+Z')
    expect(wordsOf(page, 'weight')).toBeUndefined()
  })
  it('that were changed again are not taken back over that, by the Undo of the change before', async () => {
    const page = await show()
    await haveOutcome(page, 'kept, dropped, moved')
    const first = notice.value?.undo
    await haveOutcome(page, 'kept, dropped, sold')
    await expect(first?.back(() => Promise.resolve({}))).rejects.toMatchObject({ code: 'CHANGED_SINCE' })
    expect(wordsOf(page, 'outcome')).toContain('sold')
    await page.press('Alt+Z') // the last one goes, and then the one before it does too
    expect(wordsOf(page, 'outcome')).toContain('moved')
    await page.press('Alt+Z')
    expect(wordsOf(page, 'outcome')).not.toContain('moved')
  })
  it.each(['changed', 'taken out'])('that another page changed meanwhile are not taken back over that: %s here', async (how) => {
    const page = await show()
    if (how === 'changed') await haveOutcome(page, 'kept, dropped, moved')
    else await click(page, 'Take out the field outcome')
    await later(2500)
    const theirs = [{ name: 'outcome', help: '', choices: ['kept', 'theirs'], default: 'kept' }]
    page.drafts.other({ fields: JSON.stringify(theirs) }, DRAFT, page.drafts.row(DRAFT).was as Record<string, string>)
    await later(11_000)
    hide() // the notice that has the way back to what was here before that
    await page.press('Alt+Z')
    expect(notice.value).toMatchObject({ failed: true, hint: expect.stringContaining('the field outcome was changed since') as string })
    expect(wordsOf(page, 'outcome')).toContain('theirs')
  })
  it('are refused where they are typed when they could not be kept', async () => {
    const page = await show()
    await page.press('Alt+F')
    for (const [name, words, why] of [['Weight', 'a, b', 'small letters'], ['outcome', 'a, b', 'already'], ['weight', 'a', 'two words'], ['weight', 'in use, in-use', 'twice']] as const) {
      await page.fill('Its name', name)
      await page.fill('One of', words)
      expect([unavailable(page, 'Add it'), page.button('Add it').textContent], name).toEqual([true, expect.stringContaining(why)])
    }
  })
  it('of a design are none of its own, as the page says', async () => {
    const page = await show({ [`${AT}/system`]: { ...SAID.builtin.page, name: 'system', kind: 'design' } }, '/l/acme/templates/system')
    expect(page.text).toContain('The five templates of a design share its one field')
    expect(page.text).not.toContain('Add a field')
  })
  it('are sent as what is new, changed, said otherwise and gone', () => {
    const one = { name: 'a', help: '', choices: ['x', 'y'], default: 'x' }
    expect(changesOf([one], [one])).toEqual({})
    expect(changesOf([one], [{ ...one, default: 'y' }])).toEqual({ fields: { a: 'x|y' }, starts: { a: 'y' } })
    expect(changesOf([one], [{ ...one, help: 'why' }])).toEqual({ field_help: { a: 'why' } })
    expect(changesOf([{ ...one, help: 'why' }], [one])).toEqual({ field_help: { a: '' } })
    expect(changesOf([one], [{ ...one, name: 'b' }])).toEqual({ fields: { b: 'x|y' }, starts: { b: 'x' }, drop: ['a'] })
  })
})

describe('the way back', () => {
  it('to the built-in one says the version it leaves, and comes back with Undo', async () => {
    const page = await show()
    page.answers[`${AT}/decision`] = { ...SAID.builtin.page, latest: 2 }
    page.answers[`POST ${AT}/decision/reset`] = () => ({ ...SAID.reset, ...undoneBy(() => { page.answers[`${AT}/decision`] = SAID.page; return {} }) })
    await page.press('Alt+W')
    await later(600)
    expect(page.of('/reset', 'POST').map(({ body }) => body)).toEqual([{ after: 2 }])
    expect(notice.value).toMatchObject({ text: 'New decision documents in acme start from the built-in template again (docs.template_reset).', hint: 'What was there is kept among its earlier versions.' })
    expect([await textOf(page), focused()]).toEqual([SAID.builtin.page.text, expect.stringContaining('Save')])
    await page.press('Alt+Z')
    await later(600)
    expect(await textOf(page)).toBe(TEXT)
  })
  it('to the built-in one shows in the versions at once, which are all still there', async () => {
    const page = await show({
      [`${AT}/decision/versions`]: SAID.versions,
      [`POST ${AT}/decision/reset`]: () => {
        page.answers[`${AT}/decision`] = { ...SAID.builtin.page, latest: SAID.page.latest }
        page.answers[`${AT}/decision/versions`] = { versions: SAID.versions.versions.map((one) => ({ ...one, in_use: false })) }
        return { ...SAID.reset, ...undoneBy() }
      },
    })
    const used = () => page.all('.template-versions li').filter((one) => one.textContent?.includes('used now')).map((one) => one.querySelector('b')?.textContent)
    await later(100)
    expect(used()).toEqual(['Version 2'])
    await click(page, 'Back to the built-in one')
    await later(600)
    expect([used(), page.all('.template-versions li').length]).toEqual([['The built-in one'], 3])
  })
  it('is not there while something is typed: it would leave a text of nothing', async () => {
    const page = await show()
    await write(page, 'x')
    expect(unavailable(page, 'Back to the built-in one')).toBe(true)
    await page.press('Alt+W')
    expect(page.of('/reset', 'POST')).toEqual([])
  })
  it('to an earlier version puts it into the text, unsaved, and what was typed comes back with Undo', async () => {
    const page = await show({ [`${AT}/decision`]: ({ query }: Asked) => (query.from_version ? SAID.earlier : SAID.page) })
    await write(page, 'typed\n')
    await click(page, 'Put it in: version 1')
    await later(100)
    expect([await textOf(page), saves(page)]).toEqual([SAID.earlier.text, []])
    await page.press('Alt+Z')
    expect(await textOf(page)).toBe(`${TEXT}typed\n`)
  })
  const earlier: Answers = { [AT]: SAID.list, [`${AT}/decision`]: ({ query }: Asked) => (query.from_version ? SAID.earlier : SAID.page) }
  it('takes out nothing that was typed since: Undo says so first, and what it takes out has an Undo too', async () => {
    const page = await show(earlier)
    await write(page, 'before\n')
    await click(page, 'Put it in: version 1')
    await later(100)
    await write(page, 'typed since\n')
    const since = `${SAID.earlier.text}typed since\n`
    await page.press('Alt+Z')
    await later(300)
    expect([await textOf(page), notice.value?.failed]).toEqual([since, true])
    expect(notice.value?.hint).toContain('Something was typed in acme’s decision template since')
    await page.press('Alt+Z')
    await later(300)
    expect([await textOf(page), notice.value?.hint]).toEqual([`${TEXT}before\n`, 'What was typed after that is out too: Undo once more has it back.'])
    await page.press('Alt+Z')
    await later(2500)
    expect([await textOf(page), page.drafts.texts(DRAFT)?.text]).toEqual([since, since])
  })
  it('and so it does when the page was left', async () => {
    const page = await show(earlier)
    await click(page, 'Put it in: version 1')
    await later(100)
    await write(page, 'typed since\n')
    await go(page, '/l/acme/templates')
    await page.press('Ctrl+Z')
    await later(2500)
    expect(notice.value?.failed).toBe(true)
    expect(page.drafts.texts(DRAFT)?.text).toBe(`${SAID.earlier.text}typed since\n`)
  })
  it('takes the fields of that version too, and is still typed over the version it began from', async () => {
    const page = await show(earlier)
    await write(page, 'typed\n')
    page.answers[`${AT}/decision`] = ({ query }: Asked) => (query.from_version ? { ...SAID.earlier, fields: SAID.builtin.page.fields } : { ...SAID.page, version: 3 })
    await later(11_000)
    await click(page, 'Put it in: version 1')
    await later(100)
    expect(page.all('.template-fields tbody tr')).toHaveLength(1)
    expect(page.text).toContain('The template was changed since you began.')
    await page.press('Ctrl+S')
    expect(saves(page)).toEqual([])
  })
})

describe('where nothing of it can be changed', () => {
  const theirs = { [`${AT}/personal%3Arunbook`]: SAID.theirs, [`${AT}/personal%3Arunbook/versions`]: SAID.versions }
  it('Personal’s is read-only in a tenant, and Use here opens the copy', async () => {
    const page = await show({ ...theirs, [`${AT}/runbook`]: SAID.copied, 'POST /api/levels/acme/use': () => ({ ...SAID.copy, ...undoneBy() }) }, '/l/acme/templates/personal%3Arunbook')
    expect(page.text).toContain('Personal · read-only in acme.')
    expect((await editorOf(page)).state.readOnly).toBe(true)
    expect(page.all('button').map((one) => one.textContent?.trim()).filter((said) => /^(Save|Back to|Add a|Drop)/.test(said ?? ''))).toEqual([])
    expect(page.asked.filter(({ path }) => path.includes('/drafts/docs.template_save'))).toEqual([])
    await page.press('Alt+N')
    await later(300)
    expect(page.of('/use', 'POST').map(({ body }) => body)).toEqual([{ of: SAID.theirs.id }])
    expect(location.pathname).toBe('/l/acme/templates/runbook')
  })
  it('an archived tenant’s shows, and each button says why it does nothing', async () => {
    const page = await show(ARCHIVED)
    expect((await editorOf(page)).state.readOnly).toBe(true)
    for (const keys of ['Ctrl+S', 'Alt+W', 'Alt+S', 'Alt+F']) await page.press(keys)
    expect(page.asked.filter(({ method, path }) => method === 'POST' && path.includes('/templates/'))).toEqual([])
    expect(page.button('Back to the built-in one').textContent).toContain('acme is archived')
    expect(await textOf(page)).toBe(TEXT)
  })
  it('a name that is none says so, and leads to those there are', async () => {
    const page = await open('/l/acme/templates/decisoin', { [`${AT}/decisoin`]: refused(404, 'TEMPLATE_UNKNOWN', 'no', 'Did you mean `decision`?') })
    expect(page.text).toContain('There is no template of that name')
    expect(page.link('See the templates of acme').getAttribute('href')).toBe('/l/acme/templates')
  })
})
