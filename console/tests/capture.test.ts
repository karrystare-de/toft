// Quick capture (`screens/inbox/CaptureBox.vue`): it opens over whatever shows, keeps what is typed
// whatever becomes of it, and saves it in the level it was opened in and nowhere else.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import { unsavedNow } from '../src/unsaved'
import { REAL } from './answers'
import { type Answers, type Asked, carrying, close, hand, later, level, open, refused, settled, type ShownPage, START, undoneBy } from './page'
import type { DraftServer } from './typing'

afterEach(close)
const KEY = 'Ctrl+Shift+Space'
const at = (path: string, of = 'acme') => `/api/levels/${of}/inbox/${path}`
const reads = ({ body }: Asked) => {
  const { text, kind } = body as { text: string; kind: string }
  const isTask = kind === 'task'
  const day = { what: 'day', words: 'fri', value: '2026-12-25' }
  const has = text.split('\n')[0]?.endsWith(' fri') ?? false
  return { title: (text.split('\n')[0] ?? '').replace(isTask ? / fri$/ : /^https:\/\//, ''), read: has && isTask ? [day] : [], left: has && !isTask ? [day] : [], read_on: '2026-12-22' }
}
const ANSWERS: Answers = {
  ...Object.fromEntries(['acme', 'personal', 'borealis'].flatMap((of) => [
    [`POST ${at('line', of)}`, reads],
    [`POST ${at('capture', of)}`, ({ body }: Asked) => ({ ...REAL.inbox.made.note, name: (body as { text: string }).text, kind: (body as { kind: string }).kind, ...undoneBy() })],
  ])),
  [`POST ${at('file')}`]: ({ body }: Asked) => ({ ...REAL.inbox.made.file, name: (body as { name: string }).name, ...undoneBy() }),
}
const show = (answers: Answers = {}, address = '/l/acme/runs', drafts?: DraftServer) => open(address, { ...ANSWERS, ...answers }, {}, drafts)
const box = (page: ShownPage) => page.all('dialog.capture-box')
const field = (page: ShownPage) => page.the('textarea', 'What to capture') as HTMLTextAreaElement
const type = (page: ShownPage, text: string) => page.fill('What to capture', text)
const kind = (page: ShownPage) => page.all('.capture-kinds [aria-pressed=true]').map((one) => one.textContent?.trim().replace(/Alt.*$/, '')).join()
const saved = (page: ShownPage, what = 'capture') => page.of(`/inbox/${what}`, 'POST').map(({ path, body }) => ({ of: path.split('/')[3], ...body as object, draft: undefined }))
async function begin(answers: Answers = {}, address?: string, drafts?: DraftServer): Promise<ShownPage> {
  const page = await show(answers, address, drafts)
  await page.press(KEY)
  return page
}

describe('its key', () => {
  it('opens it on any page, with the cursor in it, and the text is all it needs', async () => {
    const page = await begin()
    expect(box(page)).toHaveLength(1)
    expect(document.activeElement).toBe(field(page))
    await type(page, 'Call Anna')
    await page.press('Ctrl+Enter')
    expect(saved(page)).toEqual([{ of: 'acme', text: 'Call Anna', kind: 'note' }])
    expect(box(page)).toEqual([])
    expect(notice.value?.text).toBe('Captured to acme’s Inbox, as a note: Call Anna')
  })
  it('opens it over a form and over a question, which have the focus again after it', async () => {
    const page = await show({}, '/l/acme/tasks')
    await page.press('Ctrl+K')
    const under = document.activeElement
    await page.press(KEY)
    expect(document.activeElement).toBe(field(page))
    await page.press(KEY) // again: nothing
    expect(box(page)).toHaveLength(1)
    await page.press('Escape')
    expect([box(page), document.activeElement === under]).toEqual([[], true])
  })
  it('takes the caret with it as it closes, or Edge gives the field below the focus and nothing that is typed', async () => {
    const page = await begin()
    const selection = getSelection()
    selection?.selectAllChildren(page.the('dialog.capture-box h2', ''))
    expect(selection?.rangeCount).toBe(1)
    await page.press('Escape')
    expect(selection?.rangeCount).toBe(0)
    // what is marked on the page itself is still marked after a box that has no field
    selection?.selectAllChildren(page.the('h1', ''))
    await page.press('F1')
    await page.press('Escape')
    expect([box(page), selection?.rangeCount]).toEqual([[], 1])
  })
  it('has all that is typed right after it, also before the server said anything', async () => {
    const page = await show({ [`POST ${at('line')}`]: () => new Promise(() => {}) })
    void page.press(KEY)
    await Promise.resolve()
    await Promise.resolve()
    expect(document.activeElement).toBe(field(page))
    await type(page, 'x y')
    await later(5000)
    expect(field(page).value).toBe('x y')
  })
  it('has the cursor in the text whatever it was left as: no letter goes to a button', async () => {
    const page = await begin()
    await page.press('Alt+F')
    await type(page, 'What the file is')
    await page.press('Escape')
    await page.press(KEY)
    expect([kind(page), document.activeElement === field(page)]).toEqual(['File', true])
  })
  it('in Global goes to Personal, and says so', async () => {
    const page = await begin({}, '/global')
    expect(page.text).toContain('Quick capture to Personal’s Inbox')
    expect(page.text).toContain('Global holds nothing of its own, so this goes to Personal.')
    await type(page, 'Mine')
    await page.press('Ctrl+Enter')
    expect(saved(page)).toMatchObject([{ of: 'personal', text: 'Mine' }])
  })
  it('in an archived tenant says why nothing can be captured, and takes no text that would be lost', async () => {
    const page = await begin({ '/api/start': { ...START, levels: [level('personal', 1, null), level('acme', 2, 'blue', { status: 'archived' })] } })
    expect(box(page)).toEqual([])
    expect(notice.value?.text).toMatch(/acme is archived: nothing in it can be changed until you run toft tenant unarchive acme/)
  })
})

describe('the level it goes to', () => {
  it('is the one it was opened in, whatever the page behind it does', async () => {
    const page = await begin()
    await type(page, 'Of acme')
    window.history.pushState(null, '', '/l/borealis/runs')
    window.dispatchEvent(new PopStateEvent('popstate'))
    await settled()
    expect(page.text).toContain('Quick capture to acme’s Inbox')
    await page.press('Ctrl+Enter')
    expect(saved(page)).toMatchObject([{ of: 'acme' }])
  })
  it('has a text of its own', async () => {
    const none = { typed: { save: 'inbox.capture', of: '', texts: null, was: null, edit: 0, typed_at: null } }
    const page = await begin({ '/api/levels/borealis/drafts/inbox.capture/typed': none })
    await type(page, 'Of acme')
    await page.press('Escape')
    await page.press('Alt+3') // borealis
    await page.press(KEY)
    expect(page.text).toContain('Quick capture to borealis’s Inbox')
    expect(field(page).value).toBe('')
  })
})

describe('what is typed is not lost', () => {
  it('when the box is closed: it is there again, and says since when', async () => {
    const page = await begin()
    await type(page, 'Half a thought')
    await page.press('Escape')
    expect(box(page)).toEqual([])
    await later(2000)
    expect(page.drafts.row('inbox.capture').texts).toEqual({ text: 'Half a thought' })
    await page.press(KEY)
    expect(field(page).value).toBe('Half a thought')
    expect(page.text).toMatch(/Still here from .*: it was not captured/)
    expect(field(page).selectionStart).toBe('Half a thought'.length)
  })
  it('when the page and the console go: a new page has it before the box is opened', async () => {
    const page = await begin()
    await page.press('Alt+T')
    await type(page, 'Half a task')
    await later(2000)
    close()
    const again = await show({}, '/l/acme/runs', page.drafts)
    void again.press(KEY)
    await Promise.resolve()
    await Promise.resolve()
    expect(field(again).value).toBe('Half a task') // no second text beside it
    await settled()
    expect(kind(again)).toBe('Task')
  })
  it('when the save is refused: the box stays, with the text and why', async () => {
    const page = await begin({ [`POST ${at('capture')}`]: refused(409, 'TENANT_ARCHIVED', 'acme is archived', 'Unarchive it.') })
    await type(page, 'Keep me')
    await page.press('Ctrl+Enter')
    expect(field(page).value).toBe('Keep me')
    expect(page.the('dialog.capture-box .error', '').textContent).toMatch(/TENANT_ARCHIVED.*Unarchive it/)
    expect(document.activeElement).toBe(field(page))
    await later(3000)
    expect(page.drafts.row('inbox.capture').texts).toEqual({ text: 'Keep me', kind: undefined })
  })
  it('when it is refused after the box was closed: a notice says so, and opens it again', async () => {
    let answer: (said: unknown) => void = () => {}
    const page = await begin({ [`POST ${at('capture')}`]: () => new Promise((done) => { answer = done }) })
    await type(page, 'Keep me')
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    answer(refused(409, 'TITLE_TAKEN', 'it is taken', 'Change it.'))
    await settled()
    expect(notice.value).toMatchObject({ failed: true, text: 'Not captured to acme’s Inbox: it is taken' })
    await page.press('Alt+D')
    expect(field(page).value).toBe('Keep me')
  })
  it('while it is saved, slowly: nothing more is typed into that one', async () => {
    let answer: (said: unknown) => void = () => {}
    const page = await begin({ [`POST ${at('capture')}`]: () => new Promise((done) => { answer = done }) })
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    expect([field(page).readOnly, box(page).length]).toEqual([true, 1])
    await page.press('Ctrl+Enter')
    answer({ ...REAL.inbox.made.note, ...undoneBy() })
    await settled()
    expect([saved(page).length, box(page).length]).toEqual([1, 0])
  })
  it('when a capture is taken back: its text is in the box again', async () => {
    const page = await begin()
    await page.press('Alt+E')
    await type(page, 'An idea')
    await page.press('Ctrl+Enter')
    await page.press('Ctrl+Z')
    await page.press(KEY)
    expect([field(page).value, kind(page)]).toEqual(['An idea', 'Idea'])
  })
  it('when it is emptied: Undo has it again', async () => {
    const page = await begin()
    await type(page, 'Old')
    await page.press('Escape')
    await page.press(KEY)
    await page.click(page.button('Empty it'))
    expect(field(page).value).toBe('')
    await page.press('Alt+Z')
    expect(field(page).value).toBe('Old')
  })
  it('with a password in it, which is on the page alone and is said', async () => {
    const page = await begin()
    await type(page, 'The slot\npassword=hunter22')
    await later(2000)
    expect(page.drafts.row('inbox.capture').texts).toEqual({ text: 'The slot' })
    expect(field(page).value).toContain('hunter22')
    expect(page.text).toContain('Not all of it is kept')
  })
})

describe('what it is', () => {
  it('is picked by a letter, and each says what it does with the text', async () => {
    const page = await begin()
    const said: string[] = []
    for (const keys of ['Alt+T', 'Alt+E', 'Alt+L', 'Alt+F', 'Alt+G', 'Alt+N']) {
      await page.press(keys)
      said.push(`${kind(page)}: ${field(page).placeholder}`)
    }
    expect(said).toEqual([
      'Task: Ask the DBA about the lock fri !high #oracle', 'Idea: What if…', 'Link: https://', 'File: What it is, in a few words. It can stay empty.',
      'Today’s log: What just happened. The time is put in front.', 'Note: A thought, a finding, a line to keep…',
    ])
  })
  it('is a link when it is a web address alone, and one key has it a note again', async () => {
    const page = await begin()
    await type(page, 'https://docs.example.com/slots')
    expect([kind(page), page.text.includes('A web address alone, so it is a link.')]).toEqual(['Link', true])
    await type(page, 'https://docs.example.com/slots of the replication')
    expect(kind(page)).toBe('Note')
    await type(page, 'https://docs.example.com/slots')
    await page.press('Alt+N')
    expect(kind(page)).toBe('Note')
    await page.press('Ctrl+Enter')
    expect(saved(page)).toEqual([{ of: 'acme', text: 'https://docs.example.com/slots', kind: 'note' }])
  })
  it('of a task: what its line’s end says shows, and goes back into the title with a press', async () => {
    const page = await begin()
    await page.press('Alt+T')
    await type(page, 'Call Anna fri')
    await later(200)
    expect(page.text).toContain('Read at the line’s end:Due Fri 25 Dec')
    expect(page.text).toContain('Title: Call Anna')
    await page.click(page.button('Due Fri 25 Dec'))
    await page.press('Ctrl+Enter')
    expect(saved(page)).toEqual([{ of: 'acme', text: 'Call Anna fri', kind: 'task', keep: ['fri'], read_on: '2026-12-22' }])
  })
  it('of a note that ends in a day stays a note, and Alt+T makes it a task', async () => {
    const page = await begin()
    await type(page, 'Call Anna fri')
    await later(200)
    expect(page.text).toContain('“fri” stays in the title: only a task has a day.')
    await page.press('Alt+T')
    expect(kind(page)).toBe('Task')
    expect(page.text).toContain('Due Fri 25 Dec')
  })
  it('of a line for the log shows the time in front, and is in no Inbox', async () => {
    const page = await begin({ [`POST ${at('capture')}`]: () => ({ ...REAL.inbox.made.log, at: '15:00', ...undoneBy() }) })
    await page.press('Alt+G')
    await type(page, 'Restarted orders_daily')
    expect(page.text).toContain('Quick capture to today’s log of acme')
    expect(page.text).toMatch(/The line: \d\d:\d\d Restarted orders_daily/)
    await page.press('Ctrl+Enter')
    expect(notice.value).toMatchObject({ text: 'Added to today’s log of acme: 15:00 Restarted orders_daily', act: { label: 'Open the log' } })
  })
  it('of an empty one, or a link that is none, is said before anything is sent', async () => {
    const page = await begin()
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('there is nothing to capture yet')
    await page.press('Alt+L')
    await type(page, 'docs.example.com')
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('a link begins with http:// or https://')
    await page.press('Alt+F')
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('there is no file yet')
    expect(saved(page)).toEqual([])
  })
})

describe('a file', () => {
  const picture = () => new File(['png'], 'image.png', { type: 'image/png' })
  it('is not what cells of a spreadsheet are: they come with a picture of them, and are a text', async () => {
    const page = await begin()
    const data = carrying([picture()], [], 'id\tname')
    Object.assign(data, { types: [...data.types, 'text/plain', 'text/html'] })
    hand('paste', field(page), data)
    await settled()
    expect(kind(page)).toBe('Note')
  })
  it('that is pasted is taken: a picture by its time, with what is typed beside it', async () => {
    const page = await begin()
    await type(page, 'The plan of the slot')
    hand('paste', field(page), carrying([picture()]))
    await settled()
    expect([kind(page), page.text.includes('A picture, so it is a file now, named by its time.')]).toEqual(['File', true])
    const { value: name } = page.the('input', 'Its name') as HTMLInputElement
    expect(name).toMatch(/^2026-12-22 \d\d\.\d\d\.png$/)
    await page.press('Ctrl+Enter')
    expect(saved(page, 'file')).toEqual([{ of: 'acme', name, text: 'The plan of the slot', bytes: 'png' }])
    expect([box(page).length, notice.value?.text]).toEqual([0, `Captured to acme’s Inbox, as a file: ${name}`])
  })
  it('goes with one key, and what was typed is a note again', async () => {
    const page = await begin()
    await type(page, 'Words')
    hand('paste', field(page), carrying([picture()]))
    await settled()
    await page.press('Ctrl+Z')
    expect([kind(page), field(page).value, page.all('.capture-file').length]).toEqual(['Note', 'Words', 0])
  })
  it('stays on the page when the box is closed, which the browser is told of', async () => {
    const page = await begin()
    hand('drop', field(page), carrying([new File(['a,b'], 'rows.csv')]))
    await settled()
    await page.press('Escape')
    expect(unsavedNow.size).toBe(1)
    await page.press(KEY)
    expect((page.the('input', 'Its name') as HTMLInputElement).value).toBe('rows.csv')
    await page.click(page.button('Take it out'))
    expect(unsavedNow.size).toBe(0)
  })
  it('that is there already keeps what was typed with it', async () => {
    const page = await begin({ [`POST ${at('file')}`]: () => ({ id: 'F', name: 'rows.csv', kind: 'file', added: false, warnings: [{ code: 'LIBRARY_FILE_THERE', message: 'it is there', hint: '' }], runs_made: [] }) })
    await type(page, 'Seen by Anna')
    hand('drop', field(page), carrying([new File(['a,b'], 'rows.csv')]))
    await settled()
    await page.press('Ctrl+Enter')
    expect([field(page).value, kind(page), notice.value?.text]).toEqual([
      'Seen by Anna', 'Note', 'Nothing was captured: rows.csv is in the Library already. What you typed is still in the box.',
    ])
  })
  it('is one: of several, of a folder and of a second one it says so and takes none', async () => {
    const page = await begin()
    const two = [new File(['a'], 'a.csv'), new File(['b'], 'b.csv')]
    hand('drop', field(page), carrying(two))
    await settled()
    expect(page.text).toContain('2 files are more than one capture takes')
    hand('drop', field(page), carrying([], ['reports']))
    await settled()
    expect(page.text).toContain('a folder can’t be captured')
    hand('drop', field(page), carrying(two.slice(0, 1)))
    await settled()
    hand('paste', field(page), carrying([picture()]))
    await settled()
    expect(page.text).toContain('there is a file already: a.csv')
    expect((page.the('input', 'Its name') as HTMLInputElement).value).toBe('a.csv')
  })
  it('that is large is asked about, and kept all the same with a press', async () => {
    let asked = 0
    const page = await begin({ [`POST ${at('file')}`]: () => ((asked += 1) === 1 ? refused(409, 'COPY_NOT_CONFIRMED', 'it is 300 MiB', 'Ask.') : { ...REAL.inbox.made.file, ...undoneBy() }) })
    hand('drop', field(page), carrying([new File(['a'], 'a.csv')]))
    await settled()
    await later(500)
    await page.press('Ctrl+Enter')
    await later(500)
    await page.click(page.button('Keep it all the same'))
    expect(saved(page, 'file').map((one) => 'confirm' in one)).toEqual([false, true])
    expect(box(page)).toEqual([])
  })
})

describe('kept open for the next one', () => {
  it('it is empty at once, and has what is typed while the last one is saved', async () => {
    const answers: ((said: unknown) => void)[] = []
    const page = await begin({ [`POST ${at('capture')}`]: () => new Promise((done) => { answers.push(done) }) })
    await page.press('Alt+K')
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    expect(field(page).value).toBe('')
    await type(page, 'Two')
    answers[0]?.({ ...REAL.inbox.made.note, ...undoneBy() })
    await settled()
    expect([field(page).value, box(page).length]).toEqual(['Two', 1])
    await later(500)
    await page.press('Ctrl+Enter')
    answers[1]?.(refused(409, 'NO', 'no', 'no'))
    await type(page, 'Three')
    await settled()
    expect(field(page).value).toBe('Two\nThree')
    expect(saved(page).map((one) => (one as { text?: string }).text)).toEqual(['One', 'Two'])
  })
})

it('says its keys, and what is behind it has none', async () => {
  const page = await begin()
  await page.press('F1')
  expect(page.text).toMatch(/Capture.*Ctrl.*Enter/)
  vi.restoreAllMocks()
})
