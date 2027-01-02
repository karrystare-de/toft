// What Ctrl+K begins, what it lists of the page under it, and the note it always ends with. None of them
// makes anything by the Enter that picked it, and what was typed is in no address.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { BEGINS } from '../src/begins'
import { hide } from '../src/notices'
import { SAMPLES } from './addresses'
import { REAL } from './answers'
import { saysOf } from './buttons'
import { addressesSeen, type Answers, type Asked, close, focused, keptByBrowser, later, level, open, refused, settled, START } from './page'
import { leave } from './states'

afterEach(() => { leave(); vi.restoreAllMocks() })
const LEVEL = '/api/levels/acme'
type Page = Awaited<ReturnType<typeof open>>
const said = (elements: Element[]) => elements.map((one) => (one.textContent ?? '').replace(/\s+/g, ' ').trim())
const options = (page: Page) => page.all('.palette [role=option]')
const lines = (page: Page) => said(options(page))
const marked = (page: Page) => said(page.all('.palette [aria-selected=true]')).join()
const inGroup = (page: Page, name: string) => said(page.all('.palette [role=group]').filter((one) => one.querySelector('.palette-group')?.textContent?.startsWith(name)).flatMap((one) => [...one.querySelectorAll('[role=option]')]))
const at = () => decodeURIComponent(location.pathname)
const field = () => document.activeElement as HTMLInputElement
/** What was sent that changes something: that a page was opened is none of it, nor what a call would do,
 * nor what a form is told of a day that is typed. */
const sent = (page: Page) => page.asked.filter(({ method, path, body }) => method !== 'GET' && !/\/(visit|schedule\/read)$/.test(path) && (body as { params?: { dry_run?: boolean } }).params?.dry_run !== true).map(({ path, body }) => [path, body])
async function look(page: Page, text: string, ms = 1000): Promise<void> {
  await page.fill('Search and commands', text)
  await later(ms)
}
async function box(address: string, answers: Answers = {}, typed?: Record<string, string>): Promise<Page> {
  const page = await open(address, answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  await page.press('Ctrl+K')
  return page
}
/** A key that is held: its event comes again and again. */
const repeat = async (key: string) => {
  const event = new KeyboardEvent('keydown', { key, code: key, repeat: true, bubbles: true, cancelable: true, composed: true })
  document.activeElement?.dispatchEvent(event)
  await settled()
  return event.defaultPrevented
}
const arrive = async () => { await vi.dynamicImportSettled(); await later(500); await vi.dynamicImportSettled(); await later(100) }
const FIELD = { flag: '', required: false, default: null, help: '', choices: [], secret: false, confirm: false, asked: false, names: false, names_need: [], names_typed: false, kind: 'text' }
/** The forms that pages ask the server for, with one field each. */
const FORMS: Answers = Object.fromEntries(['work.create', 'work.initiative_create', 'project.new', 'storage.create', 'runtimes.create', 'backup.create'].map((name) => [`${LEVEL}/commands/${name}`, {
  name, usage: '', help: 'Make one.', about: '', tier: 'S1', does: 'changes', in: 'main', dry_run: false, fields: [{ ...FIELD, name: 'title', required: true, asked: true }],
}]))
Object.assign(FORMS, { [`${LEVEL}/projects/form`]: FORMS[`${LEVEL}/commands/storage.create`] })
const DOC = SAMPLES['documents/:id'] ?? { at: '', answers: {} }

describe('what is begun', () => {
  it.each(BEGINS.flatMap((one) => (one.path === undefined ? [] : [[one.name, { ...one, path: one.path }] as const])))('%s: Enter opens the form or the page of its screen, and makes nothing', async (name, { path, press }) => {
    const page = await box('/l/acme/runs', { ...FORMS, ...SAMPLES[path]?.answers })
    await look(page, name)
    expect(inGroup(page, 'Do it')[0]).toContain(name)
    if (!marked(page).startsWith(name)) while (!marked(page).startsWith(name)) await page.press('ArrowDown')
    await page.press('Enter')
    await repeat('Enter')
    await arrive()
    expect(at()).toBe(`/l/acme/${path}`)
    expect(sent(page)).toEqual([])
    expect(page.all('dialog.palette')).toEqual([])
    if (!press) return expect(page.all('main dialog')).toEqual([])
    const form = document.activeElement?.closest('dialog, .form-row, section') as HTMLElement
    if (name === 'Back up now') return expect(form.getAttribute('aria-label')).toBe('Back up acme now') // which first says what it would do
    if (name === 'Add files') return expect([form.getAttribute('aria-label'), focused()]).toEqual(['Add files to acme’s library', expect.stringContaining('Pick files')])
    expect(field().matches('input, textarea, select')).toBe(true)
    expect(form.querySelector('input:not([type=hidden], [disabled]), textarea, select')).toBe(field()) // the first one there
  })
  it('is found by another word too, and “new” shows all that are new', async () => {
    const page = await box('/l/acme/runs')
    await look(page, 'new')
    expect(inGroup(page, 'Do it').map((line) => line.replace(/ ?(a form|its page|asks first|quick capture)$/, ''))).toEqual([...BEGINS.map(({ name }) => name).filter((name) => name.startsWith('New')), 'Add a profile', 'Add files'])
    for (const [typed, name] of [['todo', 'New task'], ['write note', 'New note'], ['write page', 'New document'], ['capture', 'New note'], ['add query', 'New query'], ['make pipeline', 'New pipeline'], ['journal', 'Today’s log'], ['today\'s log', 'Today’s log'], ['backup', 'Back up now'], ['upload', 'Add files'], ['venv', 'New runtime'], ['create folder', 'New scope'], ['meeting', 'New entry'], ['add deadline', 'New entry'], ['appointment', 'New entry']] as const) {
      await look(page, typed)
      expect(inGroup(page, 'Do it').join(), typed).toContain(name)
    }
    for (const typed of ['n', '> new', 'ew', 'customer']) {
      await look(page, typed)
      expect(inGroup(page, 'Do it'), typed).toEqual([])
    }
  })
  it('stands above an operation that only says so, and under one that is called so', async () => {
    const operation = (name: string, help: string) => ({ name, help, tier: 'S1', in: 'main' })
    const page = await box('/l/acme/runs', { [`${LEVEL}/search`]: { artifacts: [], more: false }, [`${LEVEL}/commands`]: { operations: [operation('docs.new', 'Write a new document.'), operation('docs.add', 'Make a document of a file.'), operation('backup.create', 'Back up the level.')] } })
    for (const [typed, first] of [['new document', 'New document'], ['back up', 'Back up now'], ['add', 'docs.add'], ['docs.new', 'docs.new']] as const) {
      await look(page, typed)
      expect(marked(page), typed).toMatch(new RegExp(`^${first}`))
    }
    await look(page, 'new') // a screen is first anyway, and all that are new are seen under it
    expect(said(page.all('.palette-group')).slice(0, 3)).toEqual(['Go to', 'Do it', 'Operations'])
  })
  it('is what words name that a person types for it, before an operation that has them too', async () => {
    const operation = (name: string, help: string) => ({ name, help, tier: 'S1', in: 'main' })
    const page = await box('/l/acme/runs', { [`${LEVEL}/search`]: { artifacts: [], more: false }, [`${LEVEL}/commands`]: { operations: [
      operation('docs.new', 'Write a new document: a note from its template, to do what you like.'), operation('docs.notes', 'List the notes.'), operation('notebook.save', 'Save a note of a notebook.'), operation('work.create', 'Add a task to do: new tasks, create one.'),
    ] } })
    for (const [typed, first] of [
      ['new note', 'New note'], ['notes', 'New note'], ['new notes', 'New note'], ['add note', 'New note'], ['note new', 'New note'], ['new tasks', 'New task'], ['tasks new', 'New task'], ['create task', 'New task'],
      ['to do', 'New task'], ['to-do', 'New task'], ['new to do', 'New task'], ['todo', 'New task'], ['new docs', 'New document'], ['add a document', 'New document'], ['make projects', 'New project'], ['new ta', 'New task'],
      // but not a verb alone, a word that only finds it, or an operation's own name
      ['create', 'work.create'], ['docs.new', 'docs.new'], ['docs.notes', 'docs.notes'], ['work.create', 'work.create'], ['note list', 'docs.notes'], ['like', 'docs.new'], ['files', 'Add files'],
      // and a screen that is called so comes before both, as it did
      ['no', 'Go to Notebooks'], ['save', 'Go to Saved queries'], ['log', 'Go to Runs and jobs'], ['document', 'Go to Document page'], ['task', 'Go to Tasks'], ['note', 'Go to Notebooks'], ['template', 'Go to Templates'],
    ] as const) {
      await look(page, typed)
      expect(marked(page), typed).toMatch(new RegExp(`^${first}`))
    }
    await look(page, 'note') // which begins the name of a screen, and names the act right under it
    expect(lines(page)[1]).toMatch(/^New note/)
  })
  it('has the note of quick capture, with nothing typed in it, also in Global', async () => {
    for (const [address, to] of [['/l/acme/runs', 'to acme’s Inbox'], ['/global', 'to Personal’s Inbox']] as const) {
      const page = await box(address)
      await look(page, 'new note')
      while (!marked(page).startsWith('New note') || marked(page).includes('“')) await page.press('ArrowDown')
      await page.press('Enter')
      expect((page.the('dialog.capture-box textarea', 'What to capture') as HTMLTextAreaElement).value).toBe('')
      expect([page.the('.capture-to', '').textContent, at()]).toEqual([to, address])
      close()
    }
  })
  it('in an archived level says why not, once over them all, and Enter passes them by', async () => {
    const page = await box('/l/old/runs', { '/api/start': { ...START, levels: [...START.levels, level('old', 4, 'red', { status: 'archived' })] } })
    const why = 'old is archived: nothing in it can be changed'
    const times = () => (page.the('.palette', '').textContent ?? '').split(why).length - 1
    const head = () => said(page.all('.palette-group')).find((one) => one.startsWith('Do it'))
    await look(page, 'new')
    expect(inGroup(page, 'Do it').length).toBeGreaterThan(10)
    expect([head(), times()]).toEqual([expect.stringContaining(why), 1])
    expect(options(page).filter((one) => one.getAttribute('aria-disabled') === 'true').length).toBe(inGroup(page, 'Do it').length) // but New tenant, and the note at the end
    await look(page, 'orders')
    expect([lines(page).at(-1)?.includes(why), times()]).toEqual([true, 1]) // where no other line says it, New note does
    await look(page, 'new task')
    expect([head(), times()]).toEqual([expect.stringContaining(why), 1])
    expect(marked(page)).toBe('')
    await page.press('Enter')
    await page.click(options(page)[0] as HTMLElement)
    expect(at()).toBe('/l/old/runs')
    await page.click(options(page).at(-1) as HTMLElement) // no note either
    expect(page.all('dialog.capture-box')).toEqual([])
    await look(page, 'today’s')
    expect(marked(page)).toContain('Today’s log') // its page only shows it
    expect(head()).toBe('Do it')
    await look(page, 'new tenant')
    expect(marked(page)).toContain('New tenant') // which is no part of this one
  })
  it('in Global is a note and a tenant alone, at Personal', async () => {
    const page = await box('/global')
    await look(page, 'new')
    expect(inGroup(page, 'Do it')).toEqual(['New notequick capture, to Personal', 'New tenanta form, from Personal'])
    await look(page, 'new tenant')
    while (!marked(page).startsWith('New tenant')) await page.press('ArrowDown')
    await page.press('Enter')
    await arrive()
    expect(at()).toBe('/l/personal/tenants')
    expect(field().matches('input')).toBe(true)
  })
  it.each([['tasks', 'New task'], ['scratch', 'New query']])('is pressed on the page one is at when that has it, which stays as it is: %s', async (path, name) => {
    const page = await box(`/l/acme/${path}`, { ...FORMS, ...SAMPLES[path]?.answers }, { text: 'orders' })
    const { state } = window.history
    await look(page, name)
    expect(inGroup(page, 'On this page')).toEqual([]) // it is one thing, listed once
    await page.press('Enter')
    await settled()
    expect(field().closest('dialog')?.getAttribute('aria-label')).toBe(name)
    expect(at()).toBe(`/l/acme/${path}`)
    expect(window.history.state).toEqual(state)
  })
  it.each([
    ['a tab of its own', 'Ctrl+Enter', 'main', 'tasks'], ['the page beside', 'Alt+Enter', '.beside-page', 'tasks'],
    ['a tab of its own', 'Ctrl+Enter', 'main', 'knowledge'], ['the page beside', 'Alt+Enter', '.beside-page', 'knowledge'], // which has the button itself
  ])('opens in %s too, with its form: %s in %s from %s', async (_, keys, place, from) => {
    const page = await box(`/l/acme/${from}`, { ...SAMPLES.tasks?.answers, ...SAMPLES.knowledge?.answers })
    await look(page, 'new document')
    await page.press(keys)
    await arrive()
    expect(page.all('main dialog, .beside-page dialog')).toHaveLength(1)
    expect([page.all('.open-tabs').length, page.all('.beside-page').length]).toEqual(place === 'main' ? [1, 0] : [0, 1])
    expect(document.querySelector(place)?.contains(document.activeElement)).toBe(true)
    expect(page.the('dialog[aria-label="New document"]', '').contains(document.activeElement)).toBe(true)
  })
})

it('presses the button that says so, and no other of the same key', async () => {
  const [, folder] = Object.entries(SAMPLES).find(([name]) => name.startsWith('storage/scopes/')) ?? []
  const page = await box(`/l/acme/${folder?.at}`, { ...FORMS, ...SAMPLES.storage?.answers, ...folder?.answers })
  expect(inGroup(page, 'On this page').join()).toContain('New folder…')
  await look(page, 'new scope')
  await page.press('Enter')
  await arrive()
  expect(at()).toBe('/l/acme/storage')
  expect(field().closest('dialog, .form-row, section')?.textContent).not.toContain('older')
  expect(page.asked.map(({ path }) => path)).not.toContain(`${LEVEL}/commands/storage.mkdir`)
})

describe('a form that was opened from another page', () => {
  const FORMED = BEGINS.flatMap((one) => (one.press && one.path ? [[one.name, one.path] as const] : []))
  /** Ctrl+K at the runs, and the form that it opens; `from` is the step of the history that it was opened at. */
  async function begun(name: string, path: string, answers: Answers = {}): Promise<{ page: Page; from: unknown }> {
    const page = await box('/l/acme/runs?status=failed', { ...FORMS, ...SAMPLES.runs?.answers, ...SAMPLES[path]?.answers, ...answers })
    const from = window.history.state?.position
    await look(page, name)
    while (!marked(page).startsWith(name)) await page.press('ArrowDown')
    await page.press('Enter')
    await arrive()
    expect([at(), window.history.state?.position]).toEqual([`/l/acme/${path}`, from + 1])
    expect(field().closest('dialog')).toBeTruthy()
    return { page, from }
  }
  const isBack = (page: Page, from: unknown) => {
    expect(at() + location.search).toBe('/l/acme/runs?status=failed')
    expect(window.history.state?.position).toBe(from)
    expect(page.all('dialog')).toEqual([])
    expect(sent(page)).toEqual([])
  }
  it.each(FORMED)('%s: Esc leads back to where Ctrl+K was opened', async (name, path) => {
    const { page, from } = await begun(name, path)
    await page.press('Escape')
    await arrive()
    isBack(page, from)
  })
  it('and so does its Cancel, also after something was typed', async () => {
    const { page, from } = await begun('New document', 'knowledge')
    await page.fill('Title', 'Something')
    page.the('dialog.form-box', '').querySelector<HTMLElement>('[aria-keyshortcuts=Escape]')?.click()
    await arrive()
    isBack(page, from)
  })
  it('but what was made in it stays in sight, and so does another page that was gone to', async () => {
    const { page } = await begun('New document', 'knowledge', { [`POST ${LEVEL}/documents/new`]: { ...REAL.documents.made, id: DOC.at.split('/').at(-1) }, ...DOC.answers })
    await page.fill('Title', 'Something')
    await page.press('Ctrl+Enter')
    await arrive()
    expect(at()).toBe(`/l/acme/${DOC.at}`)
    close()
    const other = await begun('New document', 'knowledge')
    await other.page.press('F1')
    expect(other.page.all('.key-sheet')).toHaveLength(1)
    await other.page.press('Escape') // the keys only: the form is still there, and Esc is what was pressed last
    await arrive()
    expect([other.page.all('.key-sheet').length, other.page.all('dialog.form-box').length]).toEqual([0, 1])
    window.history.back()
    await arrive()
    expect([at(), window.history.state?.position]).toEqual(['/l/acme/runs', other.from]) // one step, not two
    await other.page.press('Escape')
    await arrive()
    expect([at(), window.history.state?.position]).toEqual(['/l/acme/runs', other.from])
  })
  it.each(['its key', 'a click'])('and nothing leads back from a form that its reader opened there by hand, with %s, as the first did not come', async (how) => {
    let form: unknown = refused(500, 'LEVEL_BUSY', 'the level is busy', 'Try again.')
    const page = await box('/l/acme/runs', { ...FORMS, ...SAMPLES.runs?.answers, ...SAMPLES.tasks?.answers, [`${LEVEL}/commands/work.create`]: () => form })
    await look(page, 'new task')
    await page.press('Enter')
    await arrive()
    expect([at(), page.all('main dialog').length]).toEqual(['/l/acme/tasks', 0])
    form = FORMS[`${LEVEL}/commands/work.create`]
    if (how === 'a click') await page.click(page.button('New task…'))
    else await page.press('Alt+N')
    await arrive()
    expect(page.all('main dialog')).toHaveLength(1)
    await page.press('Escape')
    await arrive()
    expect([at(), page.all('main dialog').length]).toEqual(['/l/acme/tasks', 0])
  })
  /** The page that says of each what was typed for it. A form with a draft on the server that isn't here fails. */
  const HAS_DRAFT: Record<string, string> = { 'New task': 'Tasks', 'New entry': 'Schedule', 'New query': 'Saved queries', 'New pipeline': 'Pipelines', 'New initiative': 'Initiatives' }
  const KEPT = { [`POST ${LEVEL}/queries/new/draft`]: { of: 'new', kept: true, draft: true, edit: 1, typed_at: null } }
  const typeIn = async (text: string) => {
    const one = field()
    if (!one.matches('input, textarea')) return false
    one.value = text
    one.dispatchEvent(new Event('input', { bubbles: true }))
    await settled()
    return true
  }
  it.each(FORMED)('%s: who is led back after they typed is told that it is kept, and where', async (name, path) => {
    const { page, from } = await begun(name, path, KEPT)
    const isTyped = await typeIn('hunter2')
    await later(15_000)
    const drafts = page.asked.filter((one) => one.method !== 'GET' && /\/drafts\/|\/queries\/new\/draft$/.test(one.path))
    expect(drafts.length > 0).toBe(name in HAS_DRAFT)
    await page.press('Escape')
    await arrive()
    expect([at(), window.history.state?.position]).toEqual(['/l/acme/runs', from])
    if (!isTyped) return expect([name, page.all('.notice')]).toEqual([expect.stringMatching(/^(Add files|Back up now)$/), []]) // it begins with a button
    const [told] = said([page.the('.notice', '')])
    const where = name in HAS_DRAFT ? `“${name}” on the ${HAS_DRAFT[name]} page has it.` : 'Open it again to go on.'
    expect(told).toContain(`What you typed for a ${name.toLowerCase().replace('add a', 'new')} is kept, and not saved. ${where}`)
    expect(told).not.toContain('hunter2')
  })
  it('tells it at once, and after a click on Close too; but not on its own page, nor of nothing', async () => {
    const { page, from } = await begun('New entry', 'schedule')
    await typeIn('DBA team')
    await page.click(page.the('dialog.form-box', '').querySelector('[aria-keyshortcuts=Escape]') as HTMLElement)
    await arrive()
    expect([at(), window.history.state?.position]).toEqual(['/l/acme/runs', from])
    expect(page.the('.notice', '').textContent).toContain('What you typed for a new entry is kept')
    await page.press('Ctrl+K')
    await look(page, 'new entry')
    await page.press('Enter')
    await arrive()
    expect(field().value).toBe('DBA team') // it has it, as it said
    await typeIn('')
    hide()
    await page.press('Escape')
    await arrive()
    expect([at(), page.all('.notice')]).toEqual(['/l/acme/runs', []])
    close()
    const there = await box('/l/acme/schedule', { ...FORMS, ...SAMPLES.schedule?.answers })
    await look(there, 'new entry')
    await there.press('Enter')
    await arrive()
    await typeIn('DBA team')
    await there.press('Escape')
    await arrive()
    expect([at(), there.all('.notice')]).toEqual(['/l/acme/schedule', []])
    expect(there.the('.draft-line', '').textContent).toContain('What you typed for a new entry is not saved')
  })
  it('leads back and tells it from the entry’s Close too while its picker is open, where Esc is the picker’s', async () => {
    const { page, from } = await begun('New entry', 'schedule')
    await typeIn('DBA team')
    await page.click(page.the('dialog.form-box button', 'Link something…'))
    await page.press('Escape')
    await arrive()
    expect([at(), page.all('dialog.form-box').length]).toEqual(['/l/acme/schedule', 1]) // the picker's
    await page.click(page.the('dialog.form-box button', 'Link something…'))
    const button = page.the('dialog.form-box .entry-last button', 'Close')
    expect(button.getAttribute('aria-keyshortcuts')).toBe(null)
    await page.click(button)
    await arrive()
    expect([at(), window.history.state?.position]).toEqual(['/l/acme/runs', from])
    expect(page.the('.notice', '').textContent).toContain('What you typed for a new entry is kept')
  })
  it.each(['Ctrl+Enter', 'a click'])('stays on its page when it was made there, with %s', async (how) => {
    const { page } = await begun('New entry', 'schedule')
    await typeIn('DBA team')
    if (how === 'a click') await page.click(page.the('dialog.form-box button', 'Add it'))
    else await page.press(how)
    await arrive()
    expect(page.of('/schedule/create', 'POST')).toHaveLength(1)
    expect([at(), page.all('dialog').length]).toEqual(['/l/acme/schedule', 0])
    expect(page.the('.notice', '').textContent).not.toContain('What you typed')
  })
  it('says nothing to who went back by themselves', async () => {
    const { page, from } = await begun('New entry', 'schedule')
    await typeIn('DBA team')
    await page.press('F1')
    await page.press('Escape') // the keys only: the form is still there, and Esc is what was pressed last
    await arrive()
    window.history.back()
    await arrive()
    expect([at(), window.history.state?.position]).toEqual(['/l/acme/runs', from])
    expect(page.all('.notice')).toEqual([])
  })
  it('names the page beside, not the one that it was opened next to', async () => {
    const page = await box('/l/acme/runs', { ...FORMS, ...SAMPLES.runs?.answers, ...SAMPLES.knowledge?.answers, ...SAMPLES.schedule?.answers })
    await look(page, 'new document')
    await page.press('Alt+Enter')
    await arrive()
    await page.press('Escape')
    await arrive()
    await page.press('Ctrl+K')
    await look(page, 'new entry')
    await page.press('Enter')
    await arrive()
    await typeIn('DBA team')
    await page.press('Escape')
    await arrive()
    expect([at(), page.all('.beside-page').length]).toEqual(['/l/acme/runs', 1])
    expect(page.the('.notice', '').textContent).toContain('on the Schedule page has it')
  })
  it('says nothing in a tab of its own and beside, where its page says it', async () => {
    for (const keys of ['Ctrl+Enter', 'Alt+Enter']) {
      const page = await box('/l/acme/runs', { ...FORMS, ...SAMPLES.runs?.answers, ...SAMPLES.schedule?.answers })
      await look(page, 'new entry')
      await page.press(keys)
      await arrive()
      await typeIn('DBA team')
      await page.press('Escape')
      await arrive()
      expect([page.all('dialog').length, page.all('.notice').length]).toEqual([0, 0])
      expect(page.the('.draft-line', '').textContent).toContain('What you typed for a new entry is not saved')
      close()
    }
  })
  it('says nothing of one that is not kept: the page says that itself, wherever its reader is', async () => {
    const { page } = await begun('New query', 'queries', { [`POST ${LEVEL}/queries/new/draft`]: refused(500, 'DISK_FULL', 'the disk is full', 'Make room.') })
    await typeIn('orders')
    await later(15_000)
    await page.press('Escape')
    await arrive()
    expect([at(), page.all('.notice')]).toEqual(['/l/acme/runs', []])
    expect(page.text).toContain('what you typed for a new query is not kept: the disk is full')
  })
  it('leads back after a refusal too, and stays where it is when that page was the one', async () => {
    const { page } = await begun('New document', 'knowledge', { [`POST ${LEVEL}/documents/new`]: refused(500, 'DISK_FULL', 'the disk is full', 'Make room.') })
    await page.fill('Title', 'Something')
    await page.press('Ctrl+Enter')
    await settled()
    expect(page.the('dialog.form-box', '').textContent).toContain('the disk is full')
    await page.press('Escape')
    await arrive()
    expect(at()).toBe('/l/acme/runs') // nothing was made
    close()
    const again = await box('/l/acme/knowledge', SAMPLES.knowledge?.answers)
    await look(again, 'new document')
    await again.press('Enter')
    await settled()
    expect(again.all('dialog.form-box')).toHaveLength(1)
    await again.press('Escape')
    await arrive()
    expect(at()).toBe('/l/acme/knowledge') // it is where Ctrl+K was opened
  })
  it('stays in a tab of its own and beside, which were asked for; opened from beside it leads back there', async () => {
    for (const keys of ['Ctrl+Enter', 'Alt+Enter']) {
      const page = await box('/l/acme/runs', { ...SAMPLES.runs?.answers, ...SAMPLES.knowledge?.answers })
      await look(page, 'new document')
      await page.press(keys)
      await arrive()
      await page.press('Escape')
      await arrive()
      expect(at()).toBe(keys === 'Ctrl+Enter' ? '/l/acme/knowledge' : '/l/acme/runs')
      expect(page.all('.beside-page')).toHaveLength(keys === 'Ctrl+Enter' ? 0 : 1)
      if (keys === 'Alt+Enter') {
        const name = () => page.the('.beside-bar b', '').textContent
        const before = name()
        Object.assign(page.answers, SAMPLES.queries?.answers)
        await page.press('Ctrl+K')
        await look(page, 'new query')
        await page.press('Enter')
        await arrive()
        expect([page.all('.beside-page dialog').length, name() === before]).toEqual([1, false])
        await page.press('Escape')
        await arrive()
        expect([page.all('dialog').length, name(), at()]).toEqual([0, before, '/l/acme/runs'])
      }
      close()
    }
  })
})

describe('on the way to a form', () => {
  /** The knowledge page, whose buttons come when the test says so. */
  async function onTheWay(): Promise<{ page: Page; there: () => Promise<void> }> {
    let done = () => {}
    const page = await box('/l/acme/runs', { ...FORMS, ...SAMPLES.projects?.answers, [`${LEVEL}/projects`]: () => new Promise((give) => { done = () => give(REAL.projects.list) }) })
    await look(page, 'new project')
    await page.press('Enter')
    await arrive()
    expect(at()).toBe('/l/acme/projects')
    expect(page.all('dialog')).toEqual([])
    return { page, there: async () => { done(); await later(100) } }
  }
  it('a letter that is typed is for the form, and no key of the page', async () => {
    const { page, there } = await onTheWay()
    for (const key of ['G', 'R']) await page.press(key)
    expect(at()).toBe('/l/acme/projects')
    await there()
    expect(page.all('dialog, .form-box').length).toBeGreaterThan(0)
    expect(field().matches('input, textarea, select')).toBe(true)
  })
  it.each([['Esc', (page: Page) => page.press('Escape')], ['another key', (page: Page) => page.press('Alt+J')], ['a click', async (page: Page) => { page.all('h1')[0]?.dispatchEvent(new Event('pointerdown', { bubbles: true, composed: true })); await settled() }]])('%s means something else, and no form comes', async (_, done) => {
    const { page, there } = await onTheWay()
    await done(page)
    await there()
    await later(1000)
    expect(page.all('main dialog')).toEqual([])
  })
})

describe('on this page', () => {
  it('has the page’s own buttons, which F1 says too, once each and none of the shell’s', async () => {
    const page = await box(`/l/acme/${DOC.at}`, DOC.answers)
    const acts = inGroup(page, 'On this page')
    expect(acts.length).toBeGreaterThan(5)
    expect(new Set(acts).size).toBe(acts.length)
    expect(acts.join('\n')).not.toMatch(/Close|new tab|Ctrl\+K/)
    await page.press('Escape')
    await page.press('F1')
    const sheet = page.the('.key-sheet', '').textContent ?? ''
    for (const line of acts) expect(sheet).toContain(line.replace(/ ?(goes to its button · )?\S+$/, ''))
  })
  it('has the keys that no button shows too, and does what they do', async () => {
    const page = await box('/l/acme/tasks', SAMPLES.tasks?.answers)
    const acts = inGroup(page, 'On this page')
    for (const line of [/^To the filter ?Alt\+Q$/, /^Show the list ?Alt\+B$/, /^To due ?Alt\+U$/, /^To what is late or due today ?Alt\+F$/]) expect(acts).toEqual(expect.arrayContaining([expect.stringMatching(line)]))
    await later(1000) // it looks again for what came to the page meanwhile, which none of its own keys did
    expect(inGroup(page, 'On this page')).toEqual(acts)
    await look(page, 'show the list')
    expect(marked(page)).toContain('Show the list')
    await page.press('Enter')
    await later(100)
    expect(location.search).toContain('show=list')
    await page.press('Ctrl+K')
    await look(page, 'to the filter')
    await page.press('Enter')
    await later(100)
    expect([page.all('dialog').length, field().matches('main input')]).toEqual([0, true])
  })
  it('marks none by itself while nothing is typed', async () => {
    const page = await box('/l/acme/tasks', SAMPLES.tasks?.answers)
    expect(inGroup(page, 'On this page').length).toBeGreaterThan(0)
    expect(marked(page)).toBe('')
    await page.press('Enter')
    expect(page.all('dialog.palette')).toHaveLength(1)
    await page.press('ArrowDown')
    expect(marked(page)).toBe(inGroup(page, 'On this page')[0])
  })
  it('does it as its key does, on the page as it was', async () => {
    const page = await open(`/l/acme/${DOC.at}`, DOC.answers)
    await vi.dynamicImportSettled()
    await settled()
    const before = page.all('main button')[0] as HTMLElement
    before.focus()
    await page.press('Ctrl+K')
    await look(page, 'versions')
    const line = marked(page)
    expect(inGroup(page, 'On this page')).toContain(line)
    await page.press('Enter')
    expect(page.all('dialog.palette')).toEqual([])
    const byBox = [page.the('main', '').textContent, focused()]
    close()
    const other = await open(`/l/acme/${DOC.at}`, DOC.answers)
    await vi.dynamicImportSettled()
    await settled()
    ;(other.all('main button')[0] as HTMLElement).focus()
    await other.press('Alt+S')
    expect(byBox).toEqual([other.the('main', '').textContent, focused()])
    expect(byBox[0]).toContain('Save version')
  })
  it('only goes to the button of one that ends something, and the Enter that picked it does not press that', async () => {
    const page = await box(`/l/acme/${DOC.at}`, DOC.answers)
    await look(page, 'trash')
    const line = inGroup(page, 'On this page').find((one) => one.includes('trash')) ?? ''
    expect(line).toContain('goes to its button')
    while (marked(page) !== line) await page.press('ArrowDown')
    await page.press('Enter')
    expect(focused()).toContain('trash') // in a menu, which is open now
    expect(await repeat('Enter')).toBe(true) // the browser would press the button with it
    await later(1000)
    expect(page.all('dialog')).toEqual([])
    expect(sent(page)).toEqual([])
  })
  it('only goes to Run too, which runs what the page shows', async () => {
    const page = await box('/l/acme/commands/storage.create', SAMPLES['commands/:operation']?.answers)
    await look(page, 'run')
    while (!marked(page).startsWith('Rungoes to its button')) await page.press('ArrowDown')
    await page.press('Enter')
    expect(focused()).toMatch(/^Run/)
    await later(600)
    expect(sent(page)).toEqual([])
  })
  it('takes the second of two quick presses, and one that is held, for the one that picked it: also that of a double click', async () => {
    for (const isKey of [true, false]) {
      const page = await box('/l/acme/runs', SAMPLES.runs?.answers)
      const presses = vi.fn()
      const line = inGroup(page, 'On this page').find((one) => one.includes('goes to its button')) ?? ''
      expect(line).toBeTruthy()
      const pick = options(page).find((one) => one.textContent?.replace(/\s+/g, ' ').trim() === line) as HTMLElement
      while (marked(page) !== line) await page.press('ArrowDown')
      if (isKey) await page.press('Enter')
      else pick.click()
      await settled()
      const button = document.activeElement as HTMLElement
      expect(button.matches('main button')).toBe(true)
      button.addEventListener('click', presses, true)
      const press = (detail: number) => {
        if (!isKey) return button.dispatchEvent(new MouseEvent('click', { detail, bubbles: true, cancelable: true }))
        const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, composed: true })
        button.dispatchEvent(event)
        if (!event.defaultPrevented) button.click() // as the browser does
      }
      await later(80)
      press(2)
      expect(presses).not.toHaveBeenCalled()
      if (isKey) expect(await repeat('Enter')).toBe(true)
      await later(500)
      if (isKey) expect(await repeat('Enter')).toBe(true) // held since then
      press(1)
      expect(presses).toHaveBeenCalledTimes(1)
      leave()
    }
  })
  it('takes an Enter that comes right after Esc for a new one', async () => {
    const page = await open('/l/acme/runs', SAMPLES.runs?.answers)
    page.button('Re-run last failed').focus()
    await page.press('Ctrl+K')
    await page.press('Escape')
    const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, composed: true })
    document.activeElement?.dispatchEvent(event)
    expect([focused(), event.defaultPrevented]).toEqual([expect.stringContaining('Re-run last failed'), false]) // the browser presses it
  })
  it('does no other thing when the button says another one by now', async () => {
    const page = await box('/l/acme/artifacts', SAMPLES.artifacts?.answers, { text: 'x' })
    const line = inGroup(page, 'On this page').find((one) => /^Pin this page/.test(one)) ?? ''
    expect(line).toBeTruthy()
    const button = page.all('main button').find((one) => saysOf(one).startsWith('Pin this page')) as HTMLElement
    button.setAttribute('aria-label', 'Pin another')
    while (marked(page) !== line) await page.press('ArrowDown')
    await page.press('Enter')
    expect(document.activeElement).toBe(button)
    expect(sent(page)).toEqual([])
  })
  it('is not done by an Enter from before it was seen', async () => {
    const page = await box(`/l/acme/${DOC.at}`, DOC.answers)
    await look(page, 'versions', 0)
    await page.press('Enter')
    await later(1000)
    expect(page.all('dialog.palette')).toHaveLength(1)
    expect(inGroup(page, 'On this page')).toContain(marked(page))
  })
  it('is of the page beside when that has the focus', async () => {
    const page = await open('/l/acme/tasks', { ...FORMS, ...SAMPLES.tasks?.answers })
    await page.press('Alt+J')
    await settled()
    const side = page.the('.beside-page', '')
    side.focus()
    await page.press('Ctrl+K')
    expect(inGroup(page, 'On this page').join()).toContain('New task')
    await page.press('ArrowDown')
    while (!marked(page).startsWith('New task')) await page.press('ArrowDown')
    await page.press('Enter')
    await settled()
    expect(side.contains(document.activeElement)).toBe(true)
  })
  it('gets what comes to the page while the box is open, under what stands there', async () => {
    let come = () => undefined as unknown
    const [path, answer] = Object.entries(DOC.answers ?? {}).find(([one]) => one.endsWith(`/documents/${DOC.at.split('/')[1]}`)) ?? []
    const page = await open(`/l/acme/${DOC.at}`, { ...DOC.answers, [String(path)]: () => new Promise((done) => { come = () => done(typeof answer === 'function' ? (answer as () => unknown)() : answer) }) })
    await vi.dynamicImportSettled()
    await settled()
    await page.press('Ctrl+K')
    expect(inGroup(page, 'On this page').join()).not.toContain('Versions')
    await page.press('ArrowDown')
    const [stood, mark] = [lines(page).slice(0, -1), marked(page)]
    come()
    await later(600)
    expect(inGroup(page, 'On this page').join()).toContain('Versions')
    expect([lines(page).slice(0, stood.length), marked(page)]).toEqual([stood, mark])
    expect(new Set(inGroup(page, 'On this page')).size).toBe(inGroup(page, 'On this page').length)
    await look(page, 'versions')
    await page.press('Enter')
    expect(page.all('dialog.palette')).toEqual([])
  })
  it('gets them under those that it had', async () => {
    let come = () => undefined as unknown
    const [path, answer] = Object.entries(SAMPLES.artifacts?.answers ?? {}).find(([one]) => one.endsWith('/artifacts')) ?? []
    const page = await open('/l/acme/artifacts', { ...SAMPLES.artifacts?.answers, [String(path)]: (asked: Asked) => new Promise((done) => { come = () => done(typeof answer === 'function' ? answer(asked) : answer) }) })
    await vi.dynamicImportSettled()
    await settled()
    await page.press('Ctrl+K')
    const stood = inGroup(page, 'On this page')
    come()
    await later(600)
    const now = inGroup(page, 'On this page')
    expect(stood.length).toBeGreaterThan(0)
    expect(now.length).toBeGreaterThan(stood.length)
    expect(now.slice(0, stood.length)).toEqual(stood)
  })
  it('gets nothing of the other page while it is of the one beside', async () => {
    const page = await box(`/l/acme/${DOC.at}`, { ...DOC.answers, ...SAMPLES.tasks?.answers })
    await look(page, 'tasks')
    await page.press('Alt+Enter')
    await arrive()
    page.the('.beside-page', '').focus()
    await page.press('Ctrl+K')
    await later(600)
    expect(inGroup(page, 'On this page').join()).toContain('New task')
    await look(page, 'versions')
    expect(inGroup(page, 'On this page')).toEqual([])
  })
  it('puts one that is called just what was typed before an operation of that word, and no other', async () => {
    const operations = ['docs.versions', 'pipeline.move_to_trash', 'query.save'].map((name) => ({ ...REAL.operations[0], name, help: 'x' }))
    const page = await box(`/l/acme/${DOC.at}`, { ...DOC.answers, [`${LEVEL}/views`]: REAL.views, [`${LEVEL}/commands`]: { operations } })
    for (const text of ['versions', 'VERSIONS ']) {
      await look(page, text)
      expect(inGroup(page, 'Operations').join()).toContain('docs.versions')
      expect(marked(page)).toMatch(/^Versions/)
      expect(inGroup(page, 'On this page').filter((one) => one.startsWith('Versions'))).toHaveLength(1)
    }
    await look(page, 'docs.versions') // its own name stays the operation's
    expect(marked(page)).toContain('docs.versions')
    await look(page, 'move to') // `Move to trash` only begins so
    expect(inGroup(page, 'On this page').join()).toContain('Move to trash')
    expect(marked(page)).toContain('pipeline.move_to_trash')
    await look(page, 'move to trash')
    expect(marked(page)).toMatch(/^Move to trash ?goes to its button/)
  })
  it('leaves out what can’t be done now', async () => {
    const page = await box('/l/old/tasks', { '/api/start': { ...START, levels: [...START.levels, level('old', 4, 'red', { status: 'archived' })] } })
    expect(inGroup(page, 'On this page').join()).not.toContain('New task')
  })
  it('does nothing in a tab or beside, where the page is another one', async () => {
    const page = await box(`/l/acme/${DOC.at}`, DOC.answers)
    await look(page, 'versions')
    const line = marked(page)
    for (const keys of ['Ctrl+Enter', 'Alt+Enter']) await page.press(keys)
    expect([marked(page), page.all('dialog.palette').length]).toEqual([line, 1])
  })
})

describe('the last line', () => {
  const HELD: Answers = { [`${LEVEL}/search`]: ({ query }: Asked) => (query.text === 'slow' ? new Promise(() => undefined) : { artifacts: query.text === 'sales' ? REAL.search.artifacts : [], more: false }) }
  it('is always a new note with what was typed, which nothing but the arrows marks', async () => {
    const page = await box('/l/acme/runs', HELD)
    expect(lines(page).at(-1)).toBe('New notequick capture')
    for (const typed of ['sales', 'zzz nothing', 'slow', '> trash', 'new', 'g', '   ']) {
      await look(page, typed)
      const text = typed.trim()
      expect(lines(page).at(-1), typed).toBe(text ? `New note: “${text}”quick capture` : 'New notequick capture')
      expect(marked(page), typed).not.toContain('New note')
    }
    await look(page, 'zzz nothing')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/runs') // never by chance
    await page.press('ArrowUp')
    expect(marked(page)).toContain('New note')
  })
  const inBox = (page: Page) => page.the('dialog.capture-box textarea', 'What to capture') as HTMLTextAreaElement
  /** Enter on the last line, pressed twice and then held, as a quick hand does. */
  async function begin(page: Page, text: string): Promise<HTMLTextAreaElement> {
    await look(page, text)
    await page.press('ArrowUp')
    await page.press('Enter')
    const it = inBox(page)
    expect(document.activeElement).toBe(it)
    await later(80)
    for (const isHeld of [false, true]) {
      const event = new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', repeat: isHeld, bubbles: true, cancelable: true, composed: true })
      it.dispatchEvent(event)
      expect(event.defaultPrevented).toBe(true) // or it breaks the line
    }
    return it
  }
  it('opens quick capture with it, over the page, and captures nothing', async () => {
    const seen = addressesSeen()
    const page = await box('/l/acme/runs', HELD)
    const before = page.the('main', '').textContent
    const it = await begin(page, 'zebra crossing <b>')
    expect([it.value, it.selectionStart, it.selectionEnd, at()]).toEqual(['zebra crossing <b>', 18, 18, '/l/acme/runs'])
    expect(page.the('main', '').textContent).toBe(before)
    expect(page.the('.capture-to', '').textContent).toBe('to acme’s Inbox')
    expect(page.all('.capture-kinds [aria-pressed=true]').map((one) => one.textContent)).toEqual([expect.stringContaining('Note')])
    await later(3000)
    expect(sent(page).filter(([path]) => !String(path).includes('/drafts/') && !String(path).endsWith('/inbox/line'))).toEqual([])
    expect(seen() + keptByBrowser()).not.toMatch(/zebra|crossing/)
    const enter = new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true, cancelable: true, composed: true })
    it.dispatchEvent(enter)
    expect(enter.defaultPrevented).toBe(false) // a line of the note
  })
  it('has what was left in the box below it, and its reader where they were after Esc', async () => {
    const page = await open('/l/acme/runs', { ...HELD, ...SAMPLES.runs?.answers })
    const button = page.button('Re-run last failed')
    button.focus()
    await page.press('Ctrl+Shift+Space')
    await page.fill('What to capture', 'Left here')
    await page.press('Escape')
    await page.press('Ctrl+K')
    expect((await begin(page, 'zebra')).value).toBe('zebra')
    expect(page.the('dialog.capture-box', '').textContent).toContain('“Left here”')
    await page.press('Escape')
    expect(document.activeElement).toBe(button)
  })
  it('says that it may be cut, when the field is full', async () => {
    const page = await box('/l/acme/runs', HELD)
    await look(page, 'a'.repeat(499))
    expect(lines(page).at(-1)).not.toContain('Its first 500 letters')
    await look(page, 'a'.repeat(500))
    const says = page.the('.palette-last .palette-under', 'Its first 500 letters: this field takes no more')
    expect(says.closest('.palette-label')).toBeNull() // which is cut after two lines, as the text is long then
    expect((field() as HTMLInputElement).maxLength).toBe(500)
  })
  it('is Personal’s in Global, which the line and the box say', async () => {
    const page = await box('/global')
    await look(page, 'zebra')
    expect(lines(page).at(-1)).toBe('New note: “zebra”quick capture, to Personal')
    expect((await begin(page, 'zebra')).value).toBe('zebra')
    expect(page.the('.capture-to', '').textContent).toBe('to Personal’s Inbox')
    expect(page.the('dialog.capture-box', '').textContent).toContain('Global holds nothing of its own')
    expect(at()).toBe('/global')
  })
  it('can’t be begun in an archived level, and says why', async () => {
    const page = await box('/l/old/runs', { '/api/start': { ...START, levels: [...START.levels, level('old', 4, 'red', { status: 'archived' })] } })
    await look(page, 'zebra')
    const line = options(page).at(-1) as HTMLElement
    expect([line.getAttribute('aria-disabled'), line.textContent]).toEqual(['true', expect.stringMatching(/archived/)])
    line.click()
    await page.press('ArrowUp')
    await page.press('Enter')
    await settled()
    expect(page.all('dialog.capture-box')).toEqual([])
  })
  it('does nothing in a tab or beside, where the page is another one', async () => {
    const page = await box('/l/acme/runs', HELD)
    await look(page, 'zebra')
    await page.press('ArrowUp')
    for (const keys of ['Ctrl+Enter', 'Alt+Enter']) await page.press(keys)
    expect([page.all('dialog.palette').length, page.all('dialog.capture-box').length, marked(page)]).toEqual([1, 0, expect.stringContaining('New note')])
  })
})
