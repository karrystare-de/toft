// Quick capture (`screens/inbox/CaptureBox.vue`): it opens over whatever shows, keeps what is typed
// whatever becomes of it, and saves it in the level it was opened in and nowhere else.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { pageIn } from '../src/levels'
import { notice } from '../src/notices'
import { capturing, takeNote } from '../src/screens/inbox/capturing'
import { beside } from '../src/tabs'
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
const saved = (page: ShownPage, what = 'capture') => page.of(`/inbox/${what}`, 'POST').map(({ path, body }) => ({ of: path.split('/')[3], ...body as object, draft: undefined, once: undefined }))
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
  it('is that of the page that has the focus, of two side by side', async () => {
    const page = await show()
    beside.value = { level: 'borealis', place: pageIn('borealis', 'runs') }
    await settled()
    await page.press(KEY)
    expect(page.text).toContain('Quick capture to acme’s Inbox')
    await page.press('Escape')
    page.the('.beside-page', '').focus()
    await page.press(KEY)
    expect(page.text).toContain('Quick capture to borealis’s Inbox')
    await type(page, 'Of borealis')
    await page.press('Ctrl+Enter')
    expect(saved(page)).toMatchObject([{ of: 'borealis', text: 'Of borealis' }])
  })
  it.each([['/l/acme/capture', 'acme'], ['/l/borealis/capture', 'borealis'], ['/l/personal/capture', 'Personal'], ['/global/capture', 'Personal']])('is that of its address, %s', async (address, name) => {
    const page = await show({}, address)
    expect(page.text).toContain(`Quick capture to ${name}’s Inbox`)
  })
  it('is the only one that shows a file that was taken there', async () => {
    const page = await begin()
    hand('drop', field(page), carrying([new File(['a,b'], 'rows.csv')]))
    await settled()
    await page.press('Escape')
    await page.press('Alt+3') // borealis
    await page.press(KEY)
    expect([page.text.includes('Quick capture to borealis’s Inbox'), page.all('.capture-file').length]).toEqual([true, 0])
    await page.press('Escape')
    await page.press('Alt+2') // acme
    await page.press(KEY)
    expect((page.the('input', 'Its name') as HTMLInputElement).value).toBe('rows.csv')
  })
  it('is the only one that shows what is on its way there', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'Of acme alone')
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    capturing.value = { level: 'borealis' }
    await settled()
    expect([box(page).length, going(page), page.all('dialog.capture-box')[0]?.textContent?.includes('Of acme alone')]).toEqual([1, [], false])
  })
  it('stays when its key is pressed again, with all that is in it', async () => {
    const page = await begin()
    await type(page, 'Of acme')
    window.history.pushState(null, '', '/l/borealis/runs')
    window.dispatchEvent(new PopStateEvent('popstate'))
    await settled()
    const [before] = box(page)
    await page.press(KEY)
    expect([box(page)[0] === before, page.text.includes('Quick capture to acme’s Inbox'), field(page).value]).toEqual([true, true, 'Of acme'])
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
  it('while it is saved, slowly: it is sent once, and the box closes after it', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    // it still shows, and is in the way of no letter
    expect([field(page).value, field(page).placeholder, field(page).readOnly, box(page).length]).toEqual(['', 'One', false, 1])
    await page.press('Ctrl+Enter')
    await slow.say(0)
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
  it('that is there already leaves no word of what was sent with it, when that was kept while it waited', async () => {
    const slow = slowly()
    const page = await begin({ ...slow.answers, [`POST ${at('file')}`]: () => ({ id: 'F', name: 'rows.csv', kind: 'file', added: false, runs_made: [] }) })
    await page.press('Alt+K')
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await type(page, 'Seen by Anna')
    hand('drop', field(page), carrying([new File(['a,b'], 'rows.csv')]))
    await settled()
    await page.press('Ctrl+Enter')
    expect(sentDrafts(page)).toEqual(['Seen by Anna'])
    await slow.say(0)
    await later(3000)
    expect([field(page).value, page.drafts.row('inbox.capture').texts?.text, sentDrafts(page)]).toEqual(['Seen by Anna', 'Seen by Anna', []])
  })
  it('that nobody answered for is sent again by the same word, and the browser is told of it for as long', async () => {
    let times = 0
    const page = await begin({ [`POST ${at('file')}`]: () => ((times += 1) === 1 ? refused(503, 'CATALOG_BUSY', 'busy', 'Close it.') : { ...REAL.inbox.made.file, name: 'rows.csv', ...undoneBy() }) })
    hand('drop', field(page), carrying([new File(['a,b'], 'rows.csv')]))
    await later(500) // a box that just opened takes no yes from who typed nothing
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    expect(unsavedNow.size).toBe(1)
    await later(1500)
    const sent = page.of('/inbox/file', 'POST').map(({ body }) => (body as { once?: string }).once)
    expect([sent.length, new Set(sent).size, typeof sent[0], unsavedNow.size]).toEqual([2, 1, 'string', 0])
  })
  it('that may be there is not said to be not captured, when it can’t be asked again', async () => {
    let lose: () => void = () => undefined
    const page = await begin({ [`POST ${at('file')}`]: () => new Promise((_, no) => { lose = () => { no(new Error('lost')) } }) })
    /** All of it goes, no answer comes, and it is another file by then. */
    async function goes(meanwhile: () => Promise<unknown>): Promise<void> {
      const rows = new File(['a,b'], 'rows.csv')
      hand('drop', field(page), carrying([rows]))
      await later(500)
      await page.press('Ctrl+Enter')
      await meanwhile()
      page.sent.at(-1)?.all()
      rows.slice = () => ({ arrayBuffer: () => Promise.reject(new DOMException('gone', 'NotReadableError')) }) as unknown as Blob
      lose()
      await later(500)
    }
    await page.press('Alt+K') // it stays open
    await goes(() => type(page, 'Two'))
    expect(going(page)).toEqual([expect.stringMatching(/^Maybe not captured: “rows\.csv”.*can’t be read any more to ask again/)])
    await page.click(page.button('Discard'))
    await type(page, '')
    await goes(() => page.press('Escape'))
    expect(notice.value).toMatchObject({ failed: true, text: expect.stringMatching(/^Maybe not captured to acme’s Inbox: the connection broke/) as string })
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

/** A server that answers a capture once the test says so, in the order they came. */
function slowly() {
  const waits: ((said: unknown) => void)[] = []
  return {
    answers: { [`POST ${at('capture')}`]: () => new Promise((done) => { waits.push(done) }) } as Answers,
    now: () => waits.length,
    say: async (n: number, said: unknown = { ...REAL.inbox.made.note, name: 'One', ...undoneBy() }) => { waits[n]?.(said); await settled() },
  }
}
const words = (page: ShownPage) => saved(page).map((one) => (one as { text?: string }).text)
const onces = (page: ShownPage) => page.of('/inbox/capture', 'POST').map(({ body }) => (body as { once?: string }).once)
const going = (page: ShownPage) => page.all('.capture-sent').map((one) => (one.textContent ?? '').replace(/\s+/g, ' ').trim())
const sentDrafts = (page: ShownPage) => [...page.drafts.rows].filter(([of, { texts }]) => of.startsWith('inbox.capture:sent:') && texts).map(([, { texts }]) => texts?.text)
/** The browser's page goes, and a new one is opened on the same console. */
async function reload(page: ShownPage, answers: Answers = {}): Promise<ShownPage> {
  window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
  window.dispatchEvent(new Event('pagehide'))
  await settled()
  const { drafts } = page
  close()
  const again = await show(answers, '/l/acme/runs', drafts)
  await again.press(KEY)
  return again
}

describe('the next one, begun while the last is still being kept', () => {
  const BEGUN: Record<string, (page: ShownPage) => Promise<void>> = {
    'its key': (page) => page.press(KEY),
    'a letter': (page) => type(page, 'T'),
    'what it is to be': (page) => page.press('Alt+N'),
  }
  it.each(Object.entries(BEGUN))('%s begins it, in the box, which stays for it', async (_, begins) => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await begins(page)
    expect([document.activeElement === field(page), going(page)]).toEqual([true, [expect.stringContaining('On its way: “One”')]])
    await type(page, 'Two')
    await slow.say(0)
    expect([box(page).length, field(page).value, notice.value?.text]).toEqual([1, 'Two', 'Captured to acme’s Inbox, as a note: One'])
    await page.press('Ctrl+Enter')
    await slow.say(1)
    expect([words(page), box(page)]).toEqual([['One', 'Two'], []]) // each once, and the box closes after the last
    expect(new Set(onces(page)).size).toBe(2)
  })
  it('is of the kind that was picked for it, and the last one keeps its own', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await page.press('Alt+T')
    await slow.say(0) // nothing is typed yet, and the box stays all the same
    expect([box(page).length, kind(page)]).toEqual([1, 'Task'])
    await type(page, 'Two')
    await page.press('Ctrl+Enter')
    expect(saved(page)).toMatchObject([{ text: 'One', kind: 'note' }, { text: 'Two', kind: 'task' }])
  })
  it('is there beside the last one, when that is refused', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await type(page, 'Two')
    await slow.say(0, refused(409, 'NO', 'no', 'no'))
    expect([field(page).value, going(page)]).toEqual(['Two', [expect.stringMatching(/^Not captured: “One”/)]])
  })
  it('may be of another box, which its key opens over what is on its way', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    window.history.pushState(null, '', '/l/borealis/runs')
    window.dispatchEvent(new PopStateEvent('popstate'))
    await settled()
    await page.press(KEY)
    expect(page.text).toContain('Quick capture to borealis’s Inbox')
    await type(page, 'Two')
    await slow.say(0)
    expect([box(page).length, field(page).value]).toEqual([1, 'Two'])
  })
  it('ten in a row are ten, however quickly the hand goes on', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    const all = Array.from({ length: 10 }, (_, n) => `Thought ${n}`)
    for (const [n, text] of all.entries()) {
      if (n) await page.press(KEY)
      await type(page, text)
      await page.press('Ctrl+Enter')
    }
    for (const n of all.keys()) await slow.say(n)
    expect([words(page), new Set(onces(page)).size, box(page)]).toEqual([all, 10, []])
  })
})
describe('kept open for the next one', () => {
  it('it is empty at once, and what is typed next is a draft of its own from then on', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await page.press('Alt+K')
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    expect([field(page).value, field(page).readOnly, box(page).length]).toEqual(['', false, 1])
    expect(going(page)).toEqual([expect.stringContaining('On its way: “One”')])
    await type(page, 'Two')
    await later(2500) // One is still being saved
    expect(page.drafts.row('inbox.capture').texts).toMatchObject({ text: 'Two' })
    await slow.say(0)
    await later(2500)
    expect([field(page).value, going(page), page.drafts.row('inbox.capture').texts?.text]).toEqual(['Two', [], 'Two'])
    expect(sentDrafts(page)).toEqual([])
  })
  it('three that are sent quickly arrive as three, in their order, one after the other', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await page.press('Alt+K')
    for (const text of ['One', 'Two', 'Three']) {
      await type(page, text)
      await page.press('Ctrl+Enter')
    }
    expect([words(page), going(page).length]).toEqual([['One'], 3])
    expect(sentDrafts(page)).toEqual(['Two', 'Three']) // they wait, and are kept while they do
    await slow.say(0)
    expect(words(page)).toEqual(['One', 'Two'])
    await slow.say(1)
    await slow.say(2)
    expect([words(page), going(page), field(page).value]).toEqual([['One', 'Two', 'Three'], [], ''])
    expect(new Set(onces(page)).size).toBe(3)
    await later(3000)
    expect([...page.drafts.rows.values()].filter(({ texts }) => texts)).toEqual([])
  })
  it('one that is refused is shown beside what is typed now, and can be sent again as it was', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await page.press('Alt+K')
    await page.press('Alt+T')
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await type(page, 'Two')
    await slow.say(0, refused(409, 'TITLE_TAKEN', 'it is taken', 'Change it.'))
    expect(field(page).value).toBe('Two')
    expect(going(page)).toEqual([expect.stringMatching(/^Not captured: “One”.*it is taken.*Change it/)])
    await later(3000)
    expect([page.drafts.row('inbox.capture').texts?.text, sentDrafts(page)]).toEqual(['Two', ['One']])
    expect(page.button('Put it in the box').getAttribute('aria-disabled')).toBe('true')
    await page.click(page.button('Capture it'))
    expect([words(page), new Set(onces(page)).size, field(page).value]).toEqual([['One', 'One'], 1, 'Two'])
    expect(saved(page)[1]).toMatchObject({ kind: 'task' })
    await slow.say(1)
    expect([going(page), field(page).value]).toEqual([[], 'Two'])
  })
  it('one that is refused goes back into the box when nothing is typed there, and later on by its button', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await page.press('Alt+K')
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await slow.say(0, refused(409, 'NO', 'no', 'no'))
    expect([field(page).value, going(page)]).toEqual(['One', []])
    expect(page.the('dialog.capture-box .error', '').textContent).toContain('NO')
    await page.press('Ctrl+Enter')
    await type(page, 'Two')
    await slow.say(1, refused(409, 'NO', 'no', 'no'))
    await page.press('Ctrl+Enter') // Two
    expect(field(page).value).toBe('')
    await page.click(page.button('Put it in the box'))
    expect([field(page).value, going(page).length]).toEqual(['One', 1]) // Two is on its way
    await later(3000)
    expect(page.drafts.row('inbox.capture').texts?.text).toBe('One')
  })
  it('one that is refused can be thrown away, and Undo has it again', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await page.press('Alt+K')
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await type(page, 'Two')
    await slow.say(0, refused(409, 'NO', 'no', 'no'))
    await page.click(page.button('Discard'))
    await later(100)
    expect([going(page), sentDrafts(page), field(page).value]).toEqual([[], [], 'Two'])
    await page.press('Alt+Z')
    await later(100)
    expect([going(page).length, sentDrafts(page)]).toEqual([1, ['One']])
  })
  it('a second press of a hand that is still on the keys says nothing of an empty box', async () => {
    const page = await begin()
    await page.press('Alt+K')
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await later(150)
    await page.press('Ctrl+Enter')
    expect(page.all('dialog.capture-box .error')).toEqual([])
    expect(words(page)).toEqual(['One'])
  })
})

describe('a page that goes while something is on its way', () => {
  it('leaves what is typed now and what was sent, each as its own', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await page.press('Alt+K')
    for (const text of ['One', 'Two']) {
      await type(page, text)
      await page.press('Ctrl+Enter')
    }
    await type(page, 'Three')
    const again = await reload(page)
    expect(field(again).value).toBe('Three')
    expect(going(again)).toEqual([expect.stringMatching(/not captured: “(One|Two)”/), expect.stringMatching(/not captured: “(One|Two)”/)])
  })
  it('has what was sent and is not captured in the box of the next page: it is captured with one press, by the same word', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await page.press('Alt+T')
    await type(page, 'Call Anna fri')
    await later(200)
    await page.press('Ctrl+Enter')
    const [once] = onces(page)
    const again = await reload(page)
    expect(field(again).value).toBe('')
    await again.click(again.button('Capture it'))
    expect(saved(again)).toEqual([{ of: 'acme', text: 'Call Anna fri', kind: 'task', read_on: '2026-12-22' }])
    expect(onces(again)).toEqual([once])
    expect(going(again)).toEqual([])
    await later(3000)
    expect(sentDrafts(again)).toEqual([])
  })
  it('has nothing left there of one that was captured after all', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    window.dispatchEvent(new Event('pagehide'))
    await settled()
    expect(sentDrafts(page)).toEqual(['One'])
    await slow.say(0) // the console did it, and dropped its draft
    const again = await reload(page)
    expect([field(again).value, going(again)]).toEqual(['', []])
  })
  it('says no more of one that is captured while its line shows', async () => {
    const page = await begin(slowly().answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    const again = await reload(page)
    expect(going(again).length).toBe(1)
    for (const of of again.drafts.rows.keys()) if (of.includes('sent:')) again.drafts.put(of, null, {}) // by the request of the page that is gone
    await later(3000)
    expect([going(again), box(again).length]).toEqual([[], 1])
  })
})

describe('a save that takes long', () => {
  it('is said to be on its way when the box is opened again, and not that it was not captured', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    await page.press(KEY)
    expect([field(page).value, page.text.includes('it was not captured')]).toEqual(['', false])
    expect(going(page)).toEqual([expect.stringContaining('On its way: “One”')])
    await later(500)
    await page.press('Ctrl+Enter')
    await type(page, 'One') // the very same once more is that one
    await page.press('Ctrl+Enter')
    await slow.say(0)
    expect([words(page), box(page).length, slow.now()]).toEqual([['One'], 0, 1])
  })
  it.each([
    ['typed over another page', ['run:A', 'run:B'], ['Alt+N', 'Alt+N']], ['to be a task', ['run:A', 'run:A'], ['Alt+N', 'Alt+T']],
  ])('is not what the same words are that are %s: both are captured', async (_, abouts, kinds) => {
    const slow = slowly()
    const page = await show(slow.answers)
    for (const [n, id] of abouts.entries()) {
      capturing.value = { level: 'acme', about: { id, what: 'run', name: 'orders' } }
      await settled()
      await page.press(kinds[n] ?? '')
      await type(page, 'Look into this')
      await page.press('Ctrl+Enter')
      await page.press('Escape')
      await later(500)
    }
    await slow.say(0)
    expect(saved(page)).toEqual(abouts.map((about, n) => expect.objectContaining({ about, kind: kinds[n] === 'Alt+T' ? 'task' : 'note' })))
  })
  it('is still that once the console has it as a draft: it is of this page, and of none that is gone', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await page.press('Alt+K')
    for (const text of ['One', 'Two']) {
      await type(page, text)
      await page.press('Ctrl+Enter')
    }
    await page.press('Escape')
    expect(sentDrafts(page)).toEqual(['Two'])
    await page.press(KEY)
    await later(200)
    expect(going(page)).toEqual([expect.stringContaining('On its way: “One”'), expect.stringContaining('On its way: “Two”')])
  })
  it('is sent again by itself while the level is busy, by the same word, and the next one can be typed', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    expect([field(page).value, field(page).placeholder]).toEqual(['', 'One'])
    await slow.say(0, refused(503, 'CATALOG_BUSY', 'another program holds acme’s catalog', 'Close it.'))
    expect([field(page).value, field(page).readOnly, box(page).length]).toEqual(['', false, 1])
    expect(going(page)).toEqual([expect.stringMatching(/^Not captured yet: “One”.*another program holds acme’s catalog.*sent again/)])
    await later(1500)
    expect([words(page), new Set(onces(page)).size]).toEqual([['One', 'One'], 1])
    await slow.say(1)
    expect([going(page), notice.value?.text, box(page).length]).toEqual([[], 'Captured to acme’s Inbox, as a note: One', 0])
  })
  it('that ends while the next one is typed leaves the box to that', async () => {
    const slow = slowly()
    const page = await begin(slow.answers)
    await type(page, 'One')
    await page.press('Ctrl+Enter')
    await slow.say(0, refused(503, 'CATALOG_BUSY', 'busy', 'Close it.'))
    await type(page, 'Two')
    await later(1500)
    await slow.say(1)
    expect([box(page).length, field(page).value, document.activeElement === field(page)]).toEqual([1, 'Two', true])
  })
  it('that gets no answer at all is sent again too, and says so when the box is closed', async () => {
    let times = 0
    const page = await begin({ [`POST ${at('capture')}`]: () => { if ((times += 1) === 1) throw new TypeError('no connection'); return { ...REAL.inbox.made.note, name: 'One', already: true } } })
    await type(page, 'One')
    const sent = page.press('Ctrl+Enter')
    await page.press('Escape')
    await sent
    expect(notice.value).toMatchObject({ failed: true, text: expect.stringMatching(/^Maybe not captured to acme’s Inbox yet/) as string })
    await page.press(KEY)
    expect(going(page)).toEqual([expect.stringMatching(/^Maybe not captured yet: “One”/)])
    await later(1500)
    expect([words(page).length, new Set(onces(page)).size, notice.value?.text]).toEqual([2, 1, 'Captured to acme’s Inbox, as a note: One'])
  })
  it.each([['another level', 'Alt+3'], ['Global', 'Alt+0']])('is called a change while %s is open, when its second answer tells of no run', async (_, keys) => {
    let times = 0
    const page = await begin({ [`POST ${at('capture')}`]: () => { if ((times += 1) === 1) throw new TypeError('no connection'); return { ...REAL.inbox.made.note, name: 'One', already: true, runs_made: undefined } } })
    await type(page, 'One')
    const sent = page.press('Ctrl+Enter')
    await page.press('Escape')
    await sent
    await page.press(keys)
    await later(1500)
    const said = () => page.the('.notice-said', '').textContent
    expect(said()).toMatch(/^In acme: something was changed, today \d\d:\d\d\./)
    await page.press('Alt+2')
    expect(said()).toContain('Captured to acme’s Inbox, as a note: One')
  })
})

describe('opened with a text that a page has already', () => {
  const given = async (text: string) => { takeNote('acme', text); await settled() }
  it('has it as a note, kept as if it was typed there, and captures it when its reader says so', async () => {
    const page = await show()
    await given('https://example.com')
    expect([field(page).value, kind(page), page.text.includes('it was not captured'), document.activeElement === field(page)]).toEqual(['https://example.com', 'Note', false, true])
    await later(2500)
    expect([page.drafts.row('inbox.capture').texts, saved(page)]).toEqual([{ text: 'https://example.com', kind: 'note' }, []])
    await page.press('Ctrl+Enter')
    expect(saved(page)).toEqual([{ of: 'acme', text: 'https://example.com', kind: 'note' }])
    await page.press(KEY)
    expect(field(page).value).toBe('')
  })
  it('has what was left in the box below it, as it was', async () => {
    const page = await show()
    page.drafts.put('inbox.capture', { text: 'Left', kind: 'idea', about: ['run:R', 'run', 'orders'] }, {})
    await page.press(KEY)
    await page.press('Escape')
    await given('Given')
    expect([field(page).value, kind(page), going(page)]).toEqual(['Given', 'Note', [expect.stringMatching(/^Was left here, and is not captured: “Left”/)]])
    expect(box(page)[0]?.textContent).not.toContain('About: ')
    expect(sentDrafts(page)).toEqual(['Left']) // at once, as the box's own is the other from now on
    await later(2500)
    expect(page.drafts.row('inbox.capture').texts?.text).toBe('Given')
    await page.press('Ctrl+Enter')
    expect([words(page), box(page).length]).toEqual([['Given'], 0])
    await page.press(KEY)
    await later(3000) // the console says what it has: it is of this page
    await page.click(page.button('Put it in the box'))
    expect([field(page).value, kind(page), going(page)]).toEqual(['Left', 'Idea', []])
    expect(box(page)[0]?.textContent).toContain('About: the run orders')
  })
  it('has what was typed of it when it is opened again after a refusal, and not what it began with', async () => {
    const slow = slowly()
    const page = await show(slow.answers)
    await given('Given')
    await type(page, 'Given, and more')
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    await slow.say(0, refused(409, 'NO', 'no', 'no'))
    await page.click(page.button('Open it again'))
    expect([field(page).value, going(page)]).toEqual(['Given, and more', []])
  })
  it('has a file that was left below it too, and one that says the same goes on as it was', async () => {
    const page = await begin()
    hand('drop', field(page), carrying([new File(['a,b'], 'rows.csv')]))
    await settled()
    await page.press('Escape')
    await given('Given')
    expect([kind(page), going(page), unsavedNow.size > 0]).toEqual(['Note', [expect.stringMatching(/^Was left here, and is not captured: “rows.csv”/)], true])
    await page.press('Alt+E')
    await page.press('Escape')
    await given('Given')
    expect([field(page).value, kind(page), going(page).length]).toEqual(['Given', 'Idea', 1])
  })
})

it('says its keys, and what is behind it has none', async () => {
  const page = await begin()
  await page.press('F1')
  expect(page.text).toMatch(/Capture.*Ctrl.*Enter/)
  vi.restoreAllMocks()
})
