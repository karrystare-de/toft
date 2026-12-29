// Screen 12, Library: a level's files, the form that adds them, and the page of one file.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import { queueOf } from '../src/screens/library/copying'
import type { LibraryFile, Line, Offered, Planned } from '../src/screens/library/shapes'
import { REAL } from './answers'
import { addressesSeen, type Answers, type Asked, carrying, close, focused, hand, later, madeBy, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(() => {
  close()
  for (const level of ['acme', 'personal']) queueOf(level).last.value = []
})
const said = REAL.library
const AT = '/api/levels/acme/library'
const LIST = `${AT}`
const files = said.list.files as Line[]
const [LOST, SLIDES, , , TYPES, MERGE, OLD] = files as [Line, Line, Line, Line, Line, Line, Line]
const of = (name: Exclude<keyof typeof said.page, 'none'>) => said.page[name] as LibraryFile
const HERE: Answers = { [LIST]: said.list }
const show = (more: Answers = {}, at = '/l/acme/library') => open(at, { ...HERE, ...more })
const textOf = (element: Element | undefined | null) => (element?.textContent ?? '').replace(/\s+/g, ' ').trim()
const titles = (page: ShownPage) => page.all('.library-files td a.strong').map(textOf)
const said_ = () => `${notice.value?.text ?? ''} ${notice.value?.hint ?? ''}`.trim()

/** What adding a file does, when nothing is in its way. */
const planned = (more: Partial<Planned> = {}): Planned =>
  ({ title: null, free: null, there: null, same_size: false, asks: false, refused: null, title_refused: null, takes_over: null, ...more })
/** A server that plans files as `by` says of each. */
const planning = (by: (file: Offered) => Partial<Planned> = () => ({})): Answers => ({
  [`POST ${AT}/plan`]: ({ body }: Asked) => ({ files: (body as { files: Offered[] }).files.map((file) => planned({ title: file.title ?? file.name, ...by(file) })), most: 10 * 2 ** 30, asks_above: 2 ** 30 }),
})
let made = 0
/** A server that adds what comes, each under an id of its own. */
const adding = (more: Answers = {}): Answers => ({
  ...planning(),
  [`POST ${AT}/send`]: ({ body }: Asked) => {
    const { name, title = name } = body as { name: string; title?: string }
    const id = `NEW${(made += 1)}`
    return { ...said.added, id, name, title, added: true, moved: false, ...madeBy(id, { operation: 'docs.library_put' }) }
  },
  ...more,
})
const file = (name: string, text = name, lastModified = 1) => new File([text], name, { lastModified })
/** A drop on `target`, as a browser says it; what was made of it. */
const drag = (what: 'dragover' | 'dragleave' | 'drop', target: Element, given: File[], folders: string[] = []) =>
  hand(what, target, carrying(given, folders)) as DragEvent
async function drop(page: ShownPage, given: File[], folders: string[] = []): Promise<DragEvent> {
  const event = drag('drop', page.the('h1', 'Library'), given, folders)
  await settled()
  return event
}
async function pick(page: ShownPage, ...given: File[]): Promise<void> {
  const [input] = page.all<HTMLInputElement>('input[type=file]')
  if (!input) throw new Error('nothing takes files')
  Object.defineProperty(input, 'files', { value: given, configurable: true })
  input.dispatchEvent(new Event('change', { bubbles: true }))
  await settled()
}
const rowsOf = (page: ShownPage) => page.all('.to-add > li')
const bodies = (page: ShownPage, path: string) => page.of(path, 'POST').map(({ body }) => body)
/** Whether the browser would ask before the page goes. */
function asksToStay(): boolean {
  const event = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(event)
  return event.defaultPrevented
}

describe('the list', () => {
  it('has each file with its sign, its size, what shows it and when it came', async () => {
    const page = await show()
    expect(titles(page)).toEqual(['Grants request', 'kick-off.pptx', 'Merge by key', 'Number <b>types</b>', 'returns layout.txt', 'whiteboard.png'])
    const rows = page.all('.library-files tbody tr').map(textOf)
    expect(rows[1]).toMatch(/^PPTXkick-off\.pptxShown by the DBA team13 Bno document yettoday \d\d:00$/)
    expect(rows[3]).toContain('PDFNumber <b>types</b>docs.example.com/number-types#orders')
    expect(rows[3]).toContain('Number types to the lake and 1 more documents that name Number <b>types</b>')
    expect(rows[2]).toContain('read-only here')
    expect(page.all('.library-files b, .library-files script')).toEqual([])
    expect(page.text).toContain('5 files in acme, 1.8 KiB, and 1 of Personal’s, read-only here.')
    expect(page.link('kick-off.pptx').getAttribute('href')).toBe(`/l/acme/library/${SLIDES.id}`)
  })

  it('names the file that is missing first, and leads to its page', async () => {
    const page = await show()
    const [banner] = page.all('.lost')
    expect(textOf(banner)).toBe('The file of “Grants request” is missing. Its title, tags and links are safe; its page says how to give the file back.Open it')
    expect(banner?.querySelector('a')?.getAttribute('href')).toBe(`/l/acme/library/${LOST.id}`)
    expect(textOf(page.all('.library-files tbody tr')[0])).toContain('file missing')
  })

  it('narrows by type, level, tag, status and what is typed, and counts what each leaves', async () => {
    const page = await show()
    const choice = (name: string) => textOf(page.all('label.choice').find((one) => textOf(one).startsWith(name)))
    expect([choice('All types'), choice('PDF'), choice('Images'), choice('Text'), choice('Slides')]).toEqual(['All types6', 'PDF2', 'Images1', 'Text2', 'Slides1'])
    expect([choice('Both'), choice('acme'), choice('Personal')]).toEqual(['Both6', 'acme5', 'Personal1'])
    await page.click(page.the('label.choice', 'PDF').querySelector('input') as HTMLElement)
    expect(titles(page)).toEqual(['Grants request', 'Number <b>types</b>'])
    expect(choice('acme')).toBe('acme2')
    await page.click(page.button('Clear'))
    await page.click(page.the('.button.chip', '#orders'))
    expect(titles(page)).toEqual(['Number <b>types</b>', 'whiteboard.png'])
    await page.click(page.button('Clear'))
    await page.type('Find a file', 'DBA slides')
    expect(titles(page)).toEqual([])
    expect(page.text).toContain('No file fits all of this')
    await page.type('Find a file', 'dba KICK')
    expect(titles(page)).toEqual(['kick-off.pptx'])
    expect(page.text).toContain('1 of 6 shown')
  })

  it('writes nothing that is typed into an address', async () => {
    const seen = addressesSeen()
    const page = await show()
    await page.type('Find a file', 'secret-words')
    expect(seen()).not.toContain('secret-words')
  })

  it('finds a file by a tag above its own, and by nothing that only begins like it', async () => {
    const page = await show({}, '/l/acme/library?tags=lake')
    expect(titles(page)).toEqual(['whiteboard.png'])
    close()
    const none = await show({}, '/l/acme/library?tags=lak')
    expect(titles(none)).toEqual([])
  })

  it('sorts by each column, both ways, the largest and the newest first', async () => {
    const page = await show()
    await page.click(page.the('th button', 'Size'))
    expect(titles(page)[0]).toBe('returns layout.txt')
    expect(page.the('th', 'Size').getAttribute('aria-sort')).toBe('descending')
    await page.click(page.the('th button', 'Size'))
    expect(titles(page).at(-1)).toBe('returns layout.txt')
    await page.click(page.the('th button', 'File'))
    expect(titles(page)[0]).toBe('Grants request')
    await page.click(page.the('th button', 'File'))
    expect(titles(page)[0]).toBe('whiteboard.png')
    await page.click(page.the('th button', 'Named in'))
    expect(titles(page)[0]).toBe('Number <b>types</b>')
    await page.click(page.the('th button', 'Added'))
    expect(location.search).toBe('')
  })

  it('shows a hundred at once, and more on a press', async () => {
    const many = Array.from({ length: 250 }, (_, at) => ({ ...SLIDES, id: `F${at}`, title: `slides ${String(at).padStart(3, '0')}.pptx` }))
    const page = await show({ [LIST]: { files: many, uses: {}, more: true } })
    expect(titles(page)).toHaveLength(100)
    expect(page.text).toContain('There are more files than one page takes: the list has the 250 that changed last.')
    await page.press('Alt+M')
    expect(titles(page)).toHaveLength(200)
    await page.type('Find a file', '249')
    expect(titles(page)).toEqual(['slides 249.pptx'])
  })

  it('says how it begins, and keeps personal’s beside it', async () => {
    const page = await show({ [LIST]: { files: [MERGE], uses: {}, more: false } })
    expect(page.text).toContain('No files in acme yet, and 1 of Personal’s, read-only here.')
    expect(page.text).toContain('No files in acme’s library yet')
    expect(page.text).toContain('toft --tenant acme docs library-add FILE')
    expect(titles(page)).toEqual(['Merge by key'])
  })

  it('takes nothing in an archived tenant, and says why', async () => {
    const levels = START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
    const page = await show({ '/api/start': { ...START, levels }, ...adding() })
    const button = page.button('Add files')
    expect(button.getAttribute('aria-disabled')).toBe('true')
    expect(button.textContent).toContain('tenant unarchive acme')
    drag('dragover', page.the('h1', 'Library'), [file('a.pdf')])
    await settled()
    expect(page.text).toContain('Nothing can be added here')
    const event = await drop(page, [file('a.pdf')])
    expect(event.defaultPrevented).toBe(true)
    expect(page.all('dialog')).toEqual([])
  })

  it('is the level’s own at Personal: every tenant can show them', async () => {
    const mine = { ...SLIDES, level: 'personal' }
    const page = await open('/l/personal/library', { '/api/levels/personal/library': { files: [mine], uses: {}, more: false } })
    expect(page.text).toContain('1 file in Personal, 13 B. Every tenant can show them, and none can change them.')
    expect(page.all('label.choice').map(textOf).join()).not.toContain('Both')
    expect(page.text).not.toContain('read-only')
  })

  it('asks for no name in Global', async () => {
    const counts = (total: number) => ({ counts: [{ filter: 'total', value: null, artifacts: total }] })
    const page = await open('/global/library', { [`/api/levels/acme/artifacts/counts`]: counts(12), '/api/levels/personal/artifacts/counts': counts(1) })
    expect(page.text).toContain('The library belongs to a level')
    expect(page.text).toContain('12 files')
    expect(page.text).toContain('1 file')
    expect(page.asked.filter(({ path }) => path === '/api/levels/personal/library')).toEqual([])
  })
})

describe('the trash of the list', () => {
  const TRASH = '/l/acme/library?status=trashed'

  it('says when each goes for good, and brings one back', async () => {
    const page = await show({ [`POST ${AT}/${OLD.id}/restore`]: () => ({ id: OLD.id, title: 'old.csv', warnings: [], ...undoneBy() }), [`${AT}/${OLD.id}`]: { ...of('trashed'), status: 'active' } }, TRASH)
    expect(titles(page)).toEqual(['old.csv'])
    expect(page.text).toContain('can be restored for 30 days. Then the file goes for good.')
    expect(page.the('th', 'Goes for good')).toBeTruthy()
    expect(page.text).toMatch(/21 Jan \d\d:\d\d/)
    await page.click(page.button('Restore old.csv'))
    expect(bodies(page, '/restore')).toEqual([{}])
    expect(said_()).toContain('“old.csv” is back (docs.library_restore).')
    await page.press('Alt+Z')
    expect(page.of('/undo', 'POST')).toHaveLength(1)
  })

  it('leads to the page of one whose title is taken by now', async () => {
    const page = await show({ [`POST ${AT}/${OLD.id}/restore`]: refused(400, 'LIBRARY_FILE_EXISTS', 'another library file has that title', 'Name another.'), [`${AT}/${OLD.id}`]: of('trashed') }, TRASH)
    await page.click(page.button('Restore old.csv'))
    expect(said_()).toContain('another library file has that title')
    await page.press('Alt+D')
    expect(location.pathname).toBe(`/l/acme/library/${OLD.id}`)
  })

  it('says that it is empty', async () => {
    const page = await show({ [LIST]: { files: [SLIDES], uses: {}, more: false } }, TRASH)
    expect(page.text).toContain('Nothing of the library is in the trash')
  })
})

/** Files that were added, and that no document shows. */
const UNDO = '/api/levels/acme/changes'
describe('adding files', () => {
  it('opens a form for what is dropped, and adds all with Ctrl+Enter', async () => {
    const page = await show(adding())
    await drop(page, [file('plan.pdf', 'of the year'), file('board.jpg')])
    expect(page.the('dialog', 'Add files to acme’s library')).toBeTruthy()
    expect(bodies(page, '/library/plan')).toEqual([{ files: [
      { name: 'plan.pdf', bytes: 11, sha256: null }, { name: 'board.jpg', bytes: 9, sha256: null },
    ] }])
    expect((document.activeElement as HTMLInputElement).getAttribute('aria-label')).toBe('Title of plan.pdf')
    await page.fill('Title of plan.pdf', ' The plan ')
    await page.fill('Source', 'By mail')
    await page.fill('Tags', '#lake, meetings,, lake ')
    expect(page.button('Add 2 files')).toBeTruthy()
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/library/send')).toEqual([
      { name: 'plan.pdf', title: 'The plan', confirm: false, source: 'By mail', tags: ['lake', 'meetings'], bytes: 'of the year' },
      { name: 'board.jpg', confirm: false, source: 'By mail', tags: ['lake', 'meetings'], bytes: 'board.jpg' },
    ])
    expect(page.all('dialog')).toEqual([])
    expect(notice.value?.text).toBe('Added 2 files to acme’s library.')
  })

  it('leaves a file that was added where it is once a document shows it', async () => {
    made = 0
    const page = await show(adding({ [`POST ${UNDO}/NEW1/undo`]: refused(409, 'CHANGED_SINCE', "it can't be undone any more: a document shows it now", 'Look at it.', { over: true }) }))
    await drop(page, [file('a.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    await page.press('Alt+Z')
    expect(said_()).toMatch(/Not undone.*a document shows it now/)
  })

  it('takes back what was added with one Undo', async () => {
    made = 0
    const page = await show(adding({ [`POST ${UNDO}/NEW2/undo`]: said.deleted }))
    await drop(page, [file('a.pdf'), file('b.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    await page.press('Alt+Z')
    expect(page.asked.filter(({ path }) => path.endsWith('/undo')).map(({ path, body }) => [path, body])).toEqual([[`${UNDO}/NEW2/undo`, { with: ['NEW1'] }]])
    expect(said_()).toBe('Undone: Added 2 files to acme’s library. They are in the library’s trash for 30 days. What you gave is where it was.')
  })

  it('shows what was added at once, and marks it', async () => {
    made = 0
    let there = files
    const page = await show(adding({ [LIST]: () => ({ ...said.list, files: there }) }), '/l/acme/library?type=image')
    await page.press('Alt+N')
    expect(focused()).toContain('Pick files…')
    await pick(page, file('a.pdf'))
    there = [...files, { ...TYPES, id: 'NEW1', title: 'a.pdf', added_at: '2026-12-22T15:00:00.000+00:00' }]
    await page.press('Ctrl+Enter')
    expect(location.search).toBe('')
    expect(textOf(page.all('.is-new')[0])).toContain('a.pdf')
    expect(page.all('.is-new')).toHaveLength(1)
    expect(document.activeElement?.textContent).toBe('Library')
    await page.press('Alt+D')
    expect(location.pathname).toBe('/l/acme/library/NEW1')
  })

  it('leads to a list that has them, whatever that one was left with: from the list, and from the page of a file', async () => {
    const kept: Answers = { '/api/levels/acme/screens/library': { kept: { type: 'pdf', sort: 'title' }, names: {}, gone: [] } }
    for (const from of ['/l/acme/library', `/l/acme/library/${SLIDES.id}`]) {
      const page = await show({ ...kept, ...adding(), [`${AT}/${SLIDES.id}`]: of('other') }, from)
      drag('drop', page.the('h1', ''), [file('board.jpg')])
      await later(600)
      await page.press('Ctrl+Enter')
      await later(1000)
      expect(page.of('/library/send', 'POST'), from).toHaveLength(1)
      expect([location.pathname + location.search, page.all('.as-left')], from).toEqual(['/l/acme/library', []])
      expect(titles(page), from).toContain('whiteboard.png') // no PDF
      close()
      queueOf('acme').last.value = []
    }
  })
  it('says of each what is in its way: here, in the trash, too large, a title that is taken', async () => {
    const [, there, , trashed, taken, , large] = said.plan.files as Planned[]
    const by: Record<string, Planned | undefined> = { 'types.pdf': there, 'old.csv': trashed, 'Whiteboard.png': taken, 'disk.img': large }
    const page = await show(adding(planning((one) => by[one.name] ?? {})))
    await drop(page, Object.keys(by).map((name) => file(name)))
    const [here, away, title, disk] = rowsOf(page).map(textOf)
    expect(here).toContain('Here already, as “Number <b>types</b>”. Nothing is added.')
    expect(rowsOf(page)[0]?.querySelector('a')?.getAttribute('href')).toBe(`/l/acme/library/${there?.there?.id}`)
    expect(away).toContain('Here already, in the trash, as “old.csv”.')
    expect(title).toContain('another library file has that title already')
    expect(disk).toContain('COPY_TOO_LARGE')
    expect(disk).toContain('over the 10.0 GiB copy limit')
    expect(page.button('Add it')).toBeTruthy() // the one whose title is to be changed
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.of('/library/send', 'POST')).toEqual([])
    expect((document.activeElement as HTMLInputElement).getAttribute('aria-label')).toBe('Title of Whiteboard.png')
  })

  it('takes the free title that it offers', async () => {
    const taken = said.plan.files[4] as Planned
    const page = await show(adding(planning(({ title }) => (title === undefined ? taken : {}))))
    await drop(page, [file('Whiteboard.png')])
    await page.click(page.button('Call it “Whiteboard (2).png”'))
    expect(page.all('.to-add .error')).toEqual([])
    await later(500)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/library/send')).toMatchObject([{ name: 'Whiteboard.png', title: 'Whiteboard (2).png' }])
    expect(notice.value?.text).toBe('Added “Whiteboard (2).png” to acme’s library.')
  })

  it('says beforehand which documents would show another file than now, and adds it when that is meant', async () => {
    const shown = said.plan.files.at(-1) as Planned
    expect(shown.takes_over).toMatchObject({ id: OLD.id, trashed: true, documents: 1 })
    const page = await show(adding(planning(({ title }) => (title === undefined ? shown : {}))))
    await drop(page, [file('old.csv')])
    expect(page.the('[role=alert]', '1 document shows another file by that title, which is in the trash. Once this one has it, it shows this one instead.')).toBeTruthy()
    await later(500)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/library/send')).toMatchObject([{ name: 'old.csv', take_over: true }])
    await drop(page, [file('old.csv')])
    await page.click(page.button('Call it “old (2).csv”'))
    await later(500)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/library/send')[1]).toEqual({ name: 'old.csv', title: 'old (2).csv', confirm: false, bytes: 'old.csv' })
  })

  it('brings the file back that documents show by the title, in place of taking it from them', async () => {
    const shown = said.plan.files.at(-1) as Planned
    const taken = said.plan.files[4] as Planned
    let back = false
    const page = await show(adding({
      ...planning(() => (back ? taken : shown)),
      [`POST ${AT}/${OLD.id}/restore`]: () => { back = true; return { id: OLD.id, title: 'old.csv' } },
    }))
    await drop(page, [file('old.csv')])
    await page.click(page.button('Restore the other one'))
    expect(page.the('[role=alert]', 'another library file has that title already')).toBeTruthy()
    expect(page.button('Call it “Whiteboard (2).png”')).toBeTruthy()
  })

  it('restores one from the trash in place of adding it again', async () => {
    let trashed = true
    const there = { id: OLD.id, title: 'old.csv', missing: false, embed: '![[old.csv]]' }
    const page = await show(adding({
      ...planning(() => ({ there: { ...there, status: trashed ? 'trashed' : 'active' } })),
      [`POST ${AT}/${OLD.id}/restore`]: () => { trashed = false; return { id: OLD.id, title: 'old.csv' } },
    }))
    await drop(page, [file('old copy.csv')])
    await page.click(page.button('Restore it instead'))
    expect(textOf(rowsOf(page)[0])).toContain('Here already, as “old.csv”')
    expect(page.the('dialog button', 'None of these can be added')).toBeTruthy()
  })

  it('restores two that are pressed quickly, one after the other, and each once', async () => {
    const trashed = new Set(['A', 'B'])
    const waits: (() => void)[] = []
    const back = (id: string) => () => new Promise((done) => { waits.push(() => { trashed.delete(id); done({ id, title: `${id}.csv` }) }) })
    const page = await show(adding({
      ...planning(({ name }) => ({ there: { id: name.slice(0, 1), title: `${name.slice(0, 1)}.csv`, missing: false, embed: '', status: trashed.has(name.slice(0, 1)) ? 'trashed' : 'active' } })),
      [`POST ${AT}/A/restore`]: back('A'), [`POST ${AT}/B/restore`]: back('B'),
    }))
    await drop(page, [file('A copy.csv'), file('B copy.csv')])
    for (const name of ['A', 'B', 'B', 'A']) await page.click(page.button(`Restore it instead, ${name} copy.csv`))
    expect(page.of('/restore', 'POST').map(({ path }) => path)).toEqual([`${AT}/A/restore`])
    waits.shift()?.()
    await settled()
    waits.shift()?.()
    await settled()
    expect(page.of('/restore', 'POST').map(({ path }) => path)).toEqual([`${AT}/A/restore`, `${AT}/B/restore`])
    expect(rowsOf(page).map(textOf).filter((row) => row.includes('Here already'))).toHaveLength(2)
  })

  it('gives a missing file back to the one that lost it, as it is', async () => {
    const back = { id: LOST.id, title: 'Grants request', status: 'active', missing: true, embed: '![[Grants request]]' }
    const page = await show(adding({ ...planning(() => ({ there: back })), [`POST ${AT}/send`]: { ...said.there, id: LOST.id, title: 'Grants request' } }))
    await drop(page, [file('found again.pdf')])
    expect(textOf(rowsOf(page)[0])).toContain('It is the file that “Grants request” is missing: that one gets it back.')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/library/send')).toEqual([{ name: 'found again.pdf', confirm: false, bytes: 'found again.pdf' }])
    expect(notice.value?.text).toBe('“Grants request” has its file again.')
  })

  it('reads a file as large as one that is there, to see whether it is the same', async () => {
    const page = await show(adding(planning(({ sha256 }) => ({ same_size: true, there: sha256 ? { id: TYPES.id, title: 'Number types', status: 'active', missing: false, embed: '![[Number types]]' } : null }))))
    await drop(page, [file('copy.pdf', 'abc')])
    await vi.waitFor(() => { expect(textOf(rowsOf(page)[0])).toContain('Here already, as “Number types”') })
    expect((bodies(page, '/library/plan').at(-1) as { files: Offered[] }).files[0]?.sha256).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
  })

  it('reads such files one after the other, as each is in the page’s memory meanwhile', async () => {
    const page = await show(adding(planning(({ name, sha256 }) => ({ same_size: true, there: sha256 && name === 'c.pdf' ? { id: TYPES.id, title: 'Number types', status: 'active', missing: false, embed: '![[Number types]]' } : null }))))
    let [now, most] = [0, 0]
    const slow = (name: string) => Object.assign(file(name, name), {
      arrayBuffer: async () => {
        most = Math.max(most, now += 1)
        await Promise.resolve()
        now -= 1
        return new TextEncoder().encode(name).buffer
      },
    })
    await drop(page, ['a.pdf', 'b.pdf', 'c.pdf'].map(slow))
    await vi.waitFor(() => { expect(textOf(rowsOf(page)[2])).toContain('Here already, as “Number types”') })
    expect(most).toBe(1)
  })

  it('never reads a very large one only to ask, as it would have to be in memory whole', async () => {
    const page = await show(adding(planning(() => ({ same_size: true }))))
    const read = vi.fn(async () => new ArrayBuffer(0))
    const large = Object.defineProperties(file('disk.img'), { size: { value: 2 ** 28 + 1 }, arrayBuffer: { value: read } })
    await drop(page, [large])
    await later(300)
    await later(500)
    await page.press('Ctrl+Enter')
    expect(read).not.toHaveBeenCalled()
    expect(page.of('/library/send', 'POST')).toHaveLength(1)
  })

  it('asks about each large file before any is sent, and leaves out the one that gets a no', async () => {
    const page = await show(adding(planning(({ name }) => ({ asks: name.endsWith('.mp4') }))))
    const large = (name: string) => Object.defineProperty(file(name), 'size', { value: 1.5 * 2 ** 30 })
    await drop(page, [large('night.mp4'), file('a.pdf'), large('day.mp4')])
    expect(textOf(rowsOf(page)[0])).toContain('1.5 GiB is more than 1.0 GiB: toft asks before it copies it.')
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.the('[role=alertdialog]', 'Copy 1.5 GiB into acme’s library?').textContent).toContain('“night.mp4” is more than 1.0 GiB, so toft asks first. The other 2 are added either way.')
    await later(600)
    await page.press('Escape')
    expect(page.the('[role=alertdialog]', 'Copy').textContent).toContain('“day.mp4”')
    expect(page.of('/library/send', 'POST')).toEqual([])
    await later(600)
    await page.press('Enter')
    expect(bodies(page, '/library/send')).toMatchObject([{ name: 'a.pdf', confirm: false }, { name: 'day.mp4', confirm: true }])
    expect(notice.value?.text).toBe('Added 2 files to acme’s library. 1 was left out.')
  })

  it('asks again about a file that was left out', async () => {
    const page = await show(adding(planning(() => ({ asks: true }))))
    await drop(page, [file('night.mp4')])
    await later(500)
    await page.press('Ctrl+Enter')
    await later(600)
    await page.press('Escape')
    expect(textOf(rowsOf(page)[0])).toContain('Left out: you said no to')
    expect(page.of('/library/send', 'POST')).toEqual([])
    await page.click(page.button('Ask me again'))
    await later(600)
    await page.press('Enter')
    expect(bodies(page, '/library/send')).toMatchObject([{ name: 'night.mp4', confirm: true }])
  })

  it('takes a file once, however often it is dropped, and names a folder it can’t read', async () => {
    const page = await show(adding())
    const one = file('a.pdf')
    await drop(page, [one])
    // the second is as long as the first, and was saved at another time
    drag('drop', page.the('dialog', 'Add files'), [one, file('a.pdf', 'b.pdf', 2)], ['scans'])
    await settled()
    expect(rowsOf(page)).toHaveLength(2)
    expect(page.text).toContain('“scans” is a folder: open it and drop the files in it.')
    await page.click(page.all('.to-add button').at(-1) as HTMLElement)
    expect(rowsOf(page)).toHaveLength(1)
  })

  it('takes 200 at once, and says how many did not fit', async () => {
    const page = await show(adding())
    await drop(page, Array.from({ length: 203 }, (_, at) => file(`${at}.txt`)))
    expect(rowsOf(page)).toHaveLength(200)
    expect(page.text).toContain('200 files go at once, so 3 files did not fit.')
  })

  it('hears only the answer to the titles as they are', async () => {
    const waiting: ((answer: object) => void)[] = []
    const page = await show({ [`POST ${AT}/plan`]: () => new Promise((done) => { waiting.push(done) }) })
    await drop(page, [file('a.pdf')])
    await page.fill('Title of a.pdf', 'Another')
    await later(400)
    expect(waiting).toHaveLength(2)
    const answer = (more: Partial<Planned>) => ({ files: [planned(more)], most: 1, asks_above: 1 })
    waiting[1]?.(answer({ title: 'Another' }))
    await settled()
    waiting[0]?.(answer({ title_refused: { code: 'LIBRARY_FILE_EXISTS', message: 'it is taken' } }))
    await settled()
    expect(page.text).not.toContain('it is taken')
  })

  it.each([true, false])('waits for what the server says of the last title before it adds any (free: %s)', async (free) => {
    const waiting: ((answer: object) => void)[] = []
    const page = await show(adding({ [`POST ${AT}/plan`]: () => new Promise((done) => { waiting.push(done) }) }))
    await drop(page, [file('a.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    await page.fill('Title of a.pdf', 'Another')
    await later(400)
    const [last] = waiting.splice(-1)
    for (const early of waiting) early({ files: [planned({ title: 'a.pdf' })], most: 1, asks_above: 1 })
    await settled()
    expect(page.of('/library/send', 'POST')).toEqual([])
    last?.({ files: [planned({ title: 'Another', title_refused: free ? null : { code: 'LIBRARY_FILE_EXISTS', message: 'it is taken' } })], most: 1, asks_above: 1 })
    await settled()
    expect(bodies(page, '/library/send')).toMatchObject(free ? [{ title: 'Another' }] : [])
    if (!free) expect(page.the('dialog', 'Add files').textContent).toContain('it is taken')
  })

  it('keeps the form with what is in it when the server can’t say', async () => {
    const page = await show({ [`POST ${AT}/plan`]: refused(503, 'LEVEL_BUSY', 'the level is busy', 'Try again.') })
    await drop(page, [file('a.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.the('dialog', 'Add files').textContent).toContain('LEVEL_BUSY')
    expect(page.of('/library/send', 'POST')).toEqual([])
    expect(rowsOf(page)).toHaveLength(1)
  })

  it('says how far a file is, asks before the page goes, and stops it on a press', async () => {
    const page = await show(adding({ [`POST ${AT}/send`]: () => new Promise(() => undefined) }))
    await drop(page, [file('a.pdf', 'x'.repeat(1000)), file('b.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.all('.copying')).toEqual([]) // it may be there in a moment
    expect(asksToStay()).toBe(true)
    await later(500)
    page.sent[0]?.gone(250)
    await settled()
    const [card] = page.all('.copying')
    expect(textOf(card)).toContain('Copying “a.pdf”250 B of 1000 B (25%)')
    expect(textOf(card)).toContain('1 more file waits for it. Keep this page of the browser open')
    await page.click(page.button('Stop'))
    expect(page.sent[0]?.stopped).toBe(true)
    await later(500)
    await page.click(page.button('Stop'))
    expect(notice.value?.text).toBe('Nothing was added to acme’s library. Stopped: nothing of “a.pdf” was kept. Stopped: nothing of “b.pdf” was kept.')
    expect(asksToStay()).toBe(false)
    expect(page.all('.copying')).toEqual([])
  })

  it('can’t tell whether one is there that was stopped once all of it had gone, and says so of that one alone', async () => {
    const page = await show(adding({ [`POST ${AT}/send`]: () => new Promise(() => undefined) }))
    await drop(page, [file('a.pdf'), file('b.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    await later(500)
    page.sent[0]?.all()
    await page.click(page.button('Stop'))
    await later(500)
    await page.click(page.button('Stop'))
    expect(notice.value).toMatchObject({
      text: 'What was added to acme’s library is not known. Stopped: nothing of “b.pdf” was kept.', failed: true,
      warnings: [{ message: '“a.pdf”: it was stopped once all of it had gone, so it may be there or not', hint: 'Look for it before you give it again.' }],
    })
    await drop(page, [file('c.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    await later(500)
    page.sent[2]?.all()
    await page.click(page.button('Stop'))
    expect(notice.value).toMatchObject({ text: '“c.pdf”: it was stopped once all of it had gone, so it may be there or not', failed: true })
  })

  it('goes on when another page of the console is opened', async () => {
    let done: (answer: object) => void = () => undefined
    const page = await show(adding({ [`POST ${AT}/send`]: () => new Promise((answer) => { done = answer }), [`${AT}/${SLIDES.id}`]: of('other') }))
    await drop(page, [file('a.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    await page.click(page.link('kick-off.pptx'))
    expect(asksToStay()).toBe(true)
    done({ ...said.added, id: 'NEW', title: 'a.pdf' })
    await settled()
    expect(notice.value?.text).toBe('Added “a.pdf” to acme’s library.')
  })

  it('says why one was not added, until it is read, and takes back only the others', async () => {
    made = 0
    const send = adding()[`POST ${AT}/send`] as (asked: Asked) => object
    const page = await show(adding({
      [`POST ${AT}/send`]: (asked: Asked) => ((asked.body as { name: string }).name === 'b.pdf' ? refused(400, 'DISK_FULL', 'the disk is full', 'Free some.') : send(asked)),
      [`POST ${UNDO}/NEW1/undo`]: said.deleted,
    }))
    await drop(page, [file('a.pdf'), file('b.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    await later(20_000)
    expect(notice.value).toMatchObject({ text: 'Added “a.pdf” to acme’s library.', failed: true, warnings: [{ code: 'DISK_FULL', message: '“b.pdf”: the disk is full' }] })
    await page.press('Alt+Z')
    expect(page.of('/undo', 'POST')).toHaveLength(1)
  })

  describe('and is refused', () => {
    const THERE = 'What you typed is there when you open the form again.'
    const thereFor = (names: string) => `What you typed for ${names} is there when you open the form again.`
    const form = (page: ShownPage) => textOf(page.the('dialog', 'Add files'))
    const full = refused(400, 'DISK_FULL', 'the disk is full', 'Free some.')
    /** A server whose disk is too full for these. */
    const without = (...names: string[]): Answers => {
      const send = adding()[`POST ${AT}/send`] as (asked: Asked) => object
      return adding({ [`POST ${AT}/send`]: (asked: Asked) => (names.includes((asked.body as { name: string }).name) ? full : send(asked)) })
    }
    async function give(page: ShownPage, given: File[], typed: { titles?: Record<string, string>; source?: string; tags?: string }): Promise<void> {
      await drop(page, given)
      for (const [name, title] of Object.entries(typed.titles ?? {})) await page.fill(`Title of ${name}`, title)
      if (typed.source) await page.fill('Source', typed.source)
      if (typed.tags) await page.fill('Tags', typed.tags)
      await later(500)
      await page.press('Ctrl+Enter')
      await later(20_000)
    }
    const title = (page: ShownPage, name: string) => (page.the('input', `Title of ${name}`) as HTMLInputElement).value
    const says = (page: ShownPage) => [page.the('input', 'Source') as HTMLInputElement, page.the('input', 'Tags') as HTMLInputElement].map(({ value }) => value)

    it('has its title, its source and its tags once it is given again', async () => {
      const page = await show(without('a.pdf'))
      await give(page, [file('a.pdf')], { titles: { 'a.pdf': 'Plan' }, source: 'By mail', tags: 'lake, orders' })
      expect(notice.value).toMatchObject({ text: '“Plan”: the disk is full', hint: `Free some. ${THERE}`, failed: true })
      await drop(page, [file('a.pdf')])
      expect([title(page, 'a.pdf'), ...says(page)]).toEqual(['Plan', 'By mail', 'lake, orders'])
      expect(textOf(page.the('dialog', 'Add files'))).toContain('Filled in as you left it.')
      await page.click(page.the('dialog button', 'Start over'))
      expect([title(page, 'a.pdf'), ...says(page)]).toEqual(['a.pdf', '', ''])
    })

    it('is added under a title that toft may number once its reader has taken the typed one back', async () => {
      const page = await show(without('a.pdf'))
      await give(page, [file('a.pdf')], { titles: { 'a.pdf': 'Plan' } })
      await drop(page, [file('a.pdf')])
      await page.click(page.the('dialog button', 'Start over'))
      await later(500)
      await page.press('Ctrl+Enter')
      await later(500)
      const last = (path: string) => bodies(page, path).at(-1) as object
      // a title that is given is refused when another file has it; one that is not, numbered
      expect([last('/library/plan'), last('/library/send')]).toEqual([{ files: [expect.not.objectContaining({ title: expect.anything() })] }, expect.not.objectContaining({ title: expect.anything() })])
    })

    it('has what was typed for each while they are given again one by one', async () => {
      const page = await show(without('a.pdf', 'b.pdf'))
      await give(page, [file('a.pdf'), file('b.pdf')], { titles: { 'a.pdf': 'Plan', 'b.pdf': 'Slides' }, source: 'By mail' })
      page.answers[`POST ${AT}/send`] = adding()[`POST ${AT}/send`] as object
      await give(page, [file('b.pdf')], {})
      expect(bodies(page, `${AT}/send`).at(-1)).toMatchObject({ name: 'b.pdf', title: 'Slides', source: 'By mail' })
      await page.click(page.button('Add files'))
      expect(form(page)).toContain('Give the files again')
      await drop(page, [file('a.pdf')])
      expect([title(page, 'a.pdf'), ...says(page)]).toEqual(['Plan', 'By mail', '']) // what was typed for all is for this one too
      await later(500)
      await page.press('Ctrl+Enter')
      await later(20_000)
      await page.click(page.button('Add files'))
      expect(form(page)).not.toMatch(/Give the files again|still here/)
    })

    it('has the source and the tags that were typed for all, also where no title was, until the last is given', async () => {
      const page = await show(without('a.pdf', 'b.pdf', 'c.pdf'))
      await give(page, ['a.pdf', 'b.pdf', 'c.pdf'].map((name) => file(name)), { source: 'By mail', tags: 'lake' })
      page.answers[`POST ${AT}/send`] = adding()[`POST ${AT}/send`] as object
      for (const name of ['c.pdf', 'a.pdf']) await give(page, [file(name)], {})
      await give(page, [file('b.pdf')], { source: 'From Minh' }) // the last one's own
      expect(bodies(page, `${AT}/send`).slice(-3)).toEqual([['c.pdf', 'By mail'], ['a.pdf', 'By mail'], ['b.pdf', 'From Minh']].map(([name, source]) => expect.objectContaining({ name, source, tags: ['lake'] }) as object))
      await page.click(page.button('Add files'))
      expect(form(page)).not.toMatch(/Give the files again|still here/)
      expect(asksToStay()).toBe(false)
    })

    it('has what was typed for each also when the one that was given again is refused once more', async () => {
      const page = await show(without('a.pdf', 'b.pdf'))
      await give(page, [file('a.pdf'), file('b.pdf')], { titles: { 'a.pdf': 'Plan', 'b.pdf': 'Slides' }, source: 'By mail' })
      await give(page, [file('b.pdf')], {})
      for (const [name, is] of [['b.pdf', 'Slides'], ['a.pdf', 'Plan'], ['b.pdf', 'Slides']] as const) {
        await drop(page, [file(name)])
        expect(title(page, name)).toBe(is)
        await page.press('Escape')
      }
    })

    it('keeps the title of a file when another of its name and its size is left out', async () => {
      const page = await show(without('a.pdf'))
      await drop(page, [file('a.pdf', 'text', 1), file('a.pdf', 'text', 2)])
      const fields = () => page.all<HTMLInputElement>('.to-add input')
      for (const [at, typed] of ['One', 'Two'].entries()) {
        const field = fields()[at] as HTMLInputElement
        field.value = typed
        field.dispatchEvent(new Event('input', { bubbles: true }))
      }
      await page.click(page.all('.to-add button').find((one) => one.getAttribute('aria-label') === 'Leave out a.pdf') as HTMLElement)
      expect(fields().map(({ value }) => value)).toEqual(['Two'])
    })

    it('is asked for where only titles were typed, and other files are in the form', async () => {
      const page = await show(without('a.pdf'))
      await give(page, [file('a.pdf')], { titles: { 'a.pdf': 'Plan' } })
      await drop(page, [file('c.pdf')])
      await page.click(page.the('dialog button', 'Put it in the form'))
      expect(form(page)).toContain('Give the files again: what you typed for them is filled in then.')
      expect(form(page)).not.toContain('Filled in as you left it')
      await drop(page, [file('a.pdf')])
      expect(title(page, 'a.pdf')).toBe('Plan')
      expect(form(page)).toContain('Filled in as you left it.')
    })

    it('has them also when others were added, whose titles are done with', async () => {
      const page = await show(without('b.pdf'))
      await give(page, [file('a.pdf'), file('b.pdf')], { titles: { 'a.pdf': 'Plan', 'b.pdf': 'Slides' }, source: 'By mail' })
      expect(notice.value).toMatchObject({ text: `Added “Plan” to acme’s library. ${thereFor('“Slides”')}`, warnings: [{ message: '“Slides”: the disk is full' }] })
      await drop(page, [file('b.pdf')])
      expect([title(page, 'b.pdf'), ...says(page)]).toEqual(['Slides', 'By mail', ''])
      await drop(page, [file('a.pdf')])
      expect(title(page, 'a.pdf')).toBe('a.pdf')
    })

    it('are named where what was typed for them is said to be there', async () => {
      const names = ['b.pdf', 'c.pdf', 'd.pdf', 'e.pdf', 'f.pdf']
      const page = await show(without(...names))
      await give(page, [file('a.pdf'), ...names.map((name) => file(name))], { source: 'By mail' })
      expect(notice.value?.text).toBe(`Added “a.pdf” to acme’s library. ${thereFor('“b.pdf”, “c.pdf”, “d.pdf” and 2 more')}`)
    })

    it('has them where the form was opened again meanwhile, with nothing in it', async () => {
      let said: ((answer: object) => void) | undefined
      const page = await show(adding({ [`POST ${AT}/send`]: () => new Promise((answer) => { said = answer }) }))
      await give(page, [file('a.pdf')], { titles: { 'a.pdf': 'Plan' }, source: 'By mail' })
      await page.click(page.button('Add files'))
      said?.(full)
      await settled()
      expect(notice.value).toMatchObject({ text: '“Plan”: the disk is full', hint: 'Free some.' })
      expect(form(page)).toContain('Give the files again: what you typed for them is filled in then.')
      expect(form(page)).not.toContain('Filled in as you left it')
      await drop(page, [file('a.pdf')])
      expect([title(page, 'a.pdf'), ...says(page)]).toEqual(['Plan', 'By mail', ''])
      expect(form(page)).toContain('Filled in as you left it.')
    })

    describe('while the form has something in it', () => {
      let said: ((answer: object) => void) | undefined
      /** A server that answers for `a.pdf` once it is told to, and takes every other. */
      const waiting = (): Answers => {
        const send = adding()[`POST ${AT}/send`] as (asked: Asked) => object
        return adding({ [`POST ${AT}/send`]: (asked: Asked) => ((asked.body as { name: string }).name === 'a.pdf' ? new Promise((answer) => { said = answer }) : send(asked)) })
      }
      const ASIDE = 'Not done, and still here: “By mail, lake, Plan”.'
      const typed = { titles: { 'a.pdf': 'Plan' }, source: 'By mail', tags: 'lake' }
      async function refuse(): Promise<void> {
        said?.(full)
        await settled()
      }
      const sent = (page: ShownPage) => bodies(page, `${AT}/send`).at(-1) as { name: string; title?: string; source?: string; tags?: string[] }

      it('waits beside other files, and is added with none of them', async () => {
        const page = await show(waiting())
        await give(page, [file('a.pdf')], typed)
        await drop(page, [file('c.pdf')])
        await refuse()
        expect([title(page, 'c.pdf'), ...says(page)]).toEqual(['c.pdf', '', ''])
        expect(form(page)).toContain(ASIDE)
        expect(form(page)).not.toContain('Filled in as you left it')
        await later(500)
        await page.press('Ctrl+Enter')
        await later(20_000)
        expect(sent(page)).toMatchObject({ name: 'c.pdf' })
        expect([sent(page).source ?? '', sent(page).tags ?? []]).toEqual(['', []])
        await drop(page, [file('a.pdf')])
        expect([title(page, 'a.pdf'), ...says(page)]).toEqual(['Plan', 'By mail', 'lake'])
      })

      it('waits beside other files that have the same source', async () => {
        const page = await show(waiting())
        await give(page, [file('a.pdf')], { source: 'By mail' })
        await drop(page, [file('c.pdf')])
        await page.fill('Source', 'By mail')
        await refuse()
        expect(form(page)).toContain('Not done, and still here: “By mail”.')
      })

      it('waits beside a path that is typed there', async () => {
        const page = await show(waiting())
        await give(page, [file('a.pdf')], typed)
        await page.click(page.button('Add files'))
        await page.fill('or a path on this computer', 'D:/other.pdf')
        await refuse()
        expect(form(page)).toContain(ASIDE)
      })

      it('is seen when the very same file was given again meanwhile: with its title', async () => {
        const page = await show(waiting())
        await give(page, [file('a.pdf')], typed)
        await drop(page, [file('a.pdf')])
        expect([title(page, 'a.pdf'), ...says(page)]).toEqual(['a.pdf', '', ''])
        await refuse()
        expect([title(page, 'a.pdf'), ...says(page)]).toEqual(['Plan', 'By mail', 'lake'])
        await later(500)
        await page.press('Ctrl+Enter')
        await later(500)
        expect(sent(page)).toMatchObject({ name: 'a.pdf', title: 'Plan', source: 'By mail' })
        await refuse()
      })

      it('goes in on a press, and what was typed there waits in its place', async () => {
        const page = await show(waiting())
        await give(page, [file('a.pdf')], typed)
        await drop(page, [file('a.pdf'), file('c.pdf')])
        await page.fill('Title of c.pdf', 'Notes')
        await page.fill('Source', 'Found')
        await refuse()
        expect([title(page, 'a.pdf'), title(page, 'c.pdf'), ...says(page)]).toEqual(['a.pdf', 'Notes', 'Found', ''])
        await page.click(page.the('dialog button', 'Put it in the form'))
        expect([title(page, 'a.pdf'), title(page, 'c.pdf'), ...says(page)]).toEqual(['Plan', 'c.pdf', 'By mail', 'lake'])
        expect(form(page)).toContain('Not done, and still here: “Found, Notes”.')
        await page.click(page.the('dialog button', 'Put it in the form'))
        expect([title(page, 'a.pdf'), title(page, 'c.pdf'), ...says(page)]).toEqual(['a.pdf', 'Notes', 'Found', ''])
      })
    })

    it('waits beside other files that are given to the empty form first, until its reader puts it in', async () => {
      const page = await show(without('a.pdf'))
      await give(page, [file('a.pdf')], { titles: { 'a.pdf': 'Plan' }, source: 'By mail' })
      await page.click(page.button('Add files'))
      await drop(page, [file('c.pdf')])
      expect([title(page, 'c.pdf'), ...says(page)]).toEqual(['c.pdf', '', ''])
      expect(form(page)).toContain('Not done, and still here: “By mail, Plan”.')
      await page.click(page.the('dialog button', 'Put it in the form'))
      expect([title(page, 'c.pdf'), ...says(page)]).toEqual(['c.pdf', 'By mail', ''])
      await drop(page, [file('d.pdf')])
      expect(says(page)).toEqual(['By mail', ''])
      await page.press('Escape')
      await drop(page, [file('e.pdf')])
      expect(says(page)).toEqual(['By mail', '']) // it is what its reader has in the form since
    })

    it('waits beside its own file too when another comes with that', async () => {
      const page = await show(without('a.pdf'))
      await give(page, [file('a.pdf')], { titles: { 'a.pdf': 'Plan' } })
      await page.click(page.button('Add files'))
      await drop(page, [file('a.pdf'), file('c.pdf')])
      expect([title(page, 'a.pdf'), title(page, 'c.pdf')]).toEqual(['a.pdf', 'c.pdf'])
      expect(form(page)).toContain('Not done, and still here: “Plan”.')
      await page.click(page.the('dialog button', 'Put it in the form'))
      expect([title(page, 'a.pdf'), title(page, 'c.pdf')]).toEqual(['Plan', 'c.pdf'])
    })

    it('waits beside other files that the form is opened with, also once it was left', async () => {
      const page = await show(without('a.pdf'))
      await give(page, [file('a.pdf')], { source: 'By mail' })
      for (const others of [[file('c.pdf')], [file('a.pdf'), file('c.pdf')]]) {
        await drop(page, others)
        expect(says(page)).toEqual(['', ''])
        expect(form(page)).toContain('Not done, and still here: “By mail”.')
        await page.press('Escape')
      }
      await page.click(page.button('Add files'))
      expect(form(page)).toContain('Give the files again')
      await page.press('Escape')
      await drop(page, [file('c.pdf')])
      expect(says(page)).toEqual(['', ''])
      await page.press('Escape')
      await drop(page, [file('a.pdf')])
      expect(says(page)).toEqual(['By mail', ''])
    })

    it('has nothing, and nothing is said of it, when nothing was typed', async () => {
      const page = await show(without('a.pdf'))
      await give(page, [file('a.pdf')], {})
      expect(notice.value).toMatchObject({ text: '“a.pdf”: the disk is full', hint: 'Free some.' })
      await drop(page, [file('a.pdf')])
      expect(textOf(page.the('dialog', 'Add files'))).not.toContain('Filled in as you left it')
    })
  })

  it('says that the file could not be read, or that the answer got lost: then it may be there', async () => {
    const page = await show(adding({ [`POST ${AT}/send`]: () => { throw new Error('lost') } }))
    const moved = file('a.pdf')
    await drop(page, [moved])
    await later(500)
    moved.slice = () => ({ arrayBuffer: () => Promise.reject(new DOMException('gone', 'NotReadableError')) }) as unknown as Blob
    await page.press('Ctrl+Enter')
    expect(said_()).toContain('the browser could not read the file to its end, so nothing of it was kept')
    await drop(page, [file('b.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    expect(said_()).toContain('the connection broke before the console said what came of this')
    expect(said_()).not.toContain('othing')
    await drop(page, [file('c.pdf'), file('d.pdf')])
    await later(500)
    await page.press('Ctrl+Enter')
    await later(500)
    expect(notice.value?.text).toBe('What was added to acme’s library is not known.')
  })

  it('leaves everything as it was on Esc', async () => {
    const page = await show(adding())
    page.button('Add files').focus()
    await page.click(page.button('Add files'))
    await pick(page, file('a.pdf'))
    await page.press('Escape')
    expect(page.all('dialog')).toEqual([])
    expect(page.of('/library/send', 'POST')).toEqual([])
    expect(focused()).toContain('Add files')
  })
})

describe('a file at a path', () => {
  const PATH = '/home/me/dba answers.pdf'
  const started = (now: object) => ({ id: 'S', operation: 'docs.library_add', run_id: null, ended: false, progress: null, report: null, errors: null, warnings: [], ...now })
  const added = { ...said.added, id: 'NEW', title: 'dba answers.pdf' }
  const take = async (more: Answers = {}) => {
    const page = await show(adding({ [`POST ${AT}/look`]: said.looked, [`POST ${AT}/add`]: { started: 'S' }, ...more }))
    await page.press('Alt+N')
    await page.press('Alt+E')
    await page.fill('or a path on this computer', `"${PATH}"`)
    await page.press('Enter')
    return page
  }

  it('is copied where the server reads it, and followed to its end', async () => {
    let now: object = started({ progress: { done: 5, total: 17 } })
    const page = await take({ '/api/levels/acme/started/S': () => now })
    expect(bodies(page, '/library/look')).toEqual([{ path: PATH }])
    expect(textOf(rowsOf(page)[0])).toContain(PATH)
    expect(page.text).toContain(`toft --tenant acme docs library-add '${PATH}'`)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/library/add')).toEqual([{ confirm: false, mode: 'copy', file: PATH, once: expect.any(String) }])
    await later(500)
    expect(textOf(page.all('.copying')[0])).toContain('5 B of 17 B (29%)')
    expect(textOf(page.all('.copying')[0])).toContain('It goes on when you leave this page.')
    expect(asksToStay()).toBe(false)
    now = started({ ended: true, report: added, ...madeBy('R') })
    await later(1000)
    expect(notice.value?.text).toBe('Added “dba answers.pdf” to acme’s library.')
    expect(notice.value?.undo).toBeTruthy()
  })

  it('has its source and its title once it was refused and its path is given again', async () => {
    const page = await take({ '/api/levels/acme/started/S': started({ ended: true, errors: [{ code: 'DISK_FULL', message: 'the disk is full', hint: null }] }) })
    await page.fill(`Title of ${said.looked.name}`, 'Plan')
    await page.fill('Source', 'By mail')
    await later(500)
    await page.press('Ctrl+Enter')
    await later(1000)
    await page.press('Alt+N')
    expect(textOf(page.the('dialog', 'Add files'))).toContain('Give the files again')
    await page.press('Alt+E')
    await page.fill('or a path on this computer', '~/dba answers.pdf') // the server says which file that is
    await page.press('Enter')
    expect([`Title of ${said.looked.name}`, 'Source'].map((name) => (page.the('input', name) as HTMLInputElement).value)).toEqual(['Plan', 'By mail'])
  })

  it('has its title also when it is picked in place of that, and the other way round, by its name and its size', async () => {
    const ended = started({ ended: true, errors: [{ code: 'DISK_FULL', message: 'the disk is full', hint: null }] })
    const page = await take({ '/api/levels/acme/started/S': ended, [`POST ${AT}/send`]: refused(400, 'DISK_FULL', 'the disk is full', 'Free some.') })
    const { name, bytes } = said.looked
    const title = () => (page.the('input', `Title of ${name}`) as HTMLInputElement).value
    const add = async () => {
      await later(500)
      await page.press('Ctrl+Enter')
      await later(1000)
      await page.press('Alt+N')
    }
    await page.fill(`Title of ${name}`, 'Plan')
    await add()
    await pick(page, file(name, 'x'.repeat(bytes + 1)))
    expect(title()).toBe(name) // another one
    await page.press('Escape')
    await page.press('Alt+N')
    await pick(page, file(name, 'x'.repeat(bytes)))
    expect(title()).toBe('Plan')
    await page.fill(`Title of ${name}`, 'Plan B')
    await add()
    await page.press('Alt+E')
    await page.fill('or a path on this computer', PATH)
    await page.press('Enter')
    expect(title()).toBe('Plan B')
    await page.click(page.the('dialog button', `Leave out ${name}`))
    await pick(page, file(name, 'x'.repeat(bytes)))
    expect(title()).toBe(name) // what was typed for it went with it
  })

  it('keeps its typed title when it is in the form twice, and one of the two is left out', async () => {
    const ended = started({ ended: true, errors: [{ code: 'DISK_FULL', message: 'the disk is full', hint: null }] })
    const page = await take({ '/api/levels/acme/started/S': ended })
    const { name, bytes } = said.looked
    const titles = () => page.all<HTMLInputElement>('.to-add input').map(({ value }) => value)
    const leaveOut = () => page.click(page.all('.to-add button').find((one) => one.getAttribute('aria-label') === `Leave out ${name}`) as HTMLElement) // the first
    await page.fill(`Title of ${name}`, 'Plan')
    await later(500)
    await page.press('Ctrl+Enter')
    await later(1000)
    await page.press('Alt+N')
    await pick(page, file(name, 'x'.repeat(bytes)))
    await page.press('Alt+E')
    await page.fill('or a path on this computer', PATH)
    await page.press('Enter')
    expect(titles()).toEqual(['Plan', 'Plan'])
    await leaveOut()
    expect(titles()).toEqual(['Plan'])
    await pick(page, file(name, 'x'.repeat(bytes)))
    await leaveOut() // now the one at the path, by which the title is kept
    expect(titles()).toEqual(['Plan'])
    await leaveOut()
    await pick(page, file(name, 'x'.repeat(bytes)))
    expect(titles()).toEqual([name])
  })

  it('is moved when that is picked, which no Undo brings back', async () => {
    const page = await take({ '/api/levels/acme/started/S': started({ ended: true, report: { ...added, moved: true } }) })
    const [select] = page.all<HTMLSelectElement>('.to-add select')
    if (select) select.selectedIndex = 1
    select?.dispatchEvent(new Event('change', { bubbles: true }))
    await settled()
    expect(textOf(rowsOf(page)[0])).toContain('It goes from there once its copy is whole. No Undo brings it back.')
    expect(page.text).toContain(`library-add '${PATH}' --mode move`)
    await page.press('Ctrl+Enter')
    expect(bodies(page, '/library/add')).toMatchObject([{ mode: 'move' }])
    expect(said_()).toBe('Added “dba answers.pdf” to acme’s library. What was moved is gone from where it was. This can\'t be undone.')
  })

  it('says beside the field why a path is not taken, and keeps it', async () => {
    const page = await take({ [`POST ${AT}/look`]: refused(404, said.not_there.error.code, said.not_there.error.message, said.not_there.error.hint ?? '') })
    expect(page.the('dialog', 'Add files').textContent).toContain('FILE_NOT_FOUND')
    expect(rowsOf(page)).toEqual([])
    expect((document.activeElement as HTMLInputElement).value).toBe(`"${PATH}"`)
    await page.fill('or a path on this computer', '/home/me/x')
    expect(page.text).not.toContain('FILE_NOT_FOUND')
  })

  it('is there at Esc, also the second one, and goes on at its end', async () => {
    const page = await take()
    const SECOND = '/home/me/another one.pdf'
    await page.fill('or a path on this computer', SECOND)
    await page.press('Escape')
    expect(notice.value?.text).toBe('What you typed for a path is kept, and not saved. Open it again to go on.')
    await later(1000)
    await page.press('Alt+N')
    const box = document.activeElement as HTMLInputElement
    expect([box.value, box.selectionStart, box.selectionEnd]).toEqual([SECOND, SECOND.length, SECOND.length])
  })

  it('says why the copy failed', async () => {
    const page = await take({ '/api/levels/acme/started/S': started({ ended: true, errors: [{ code: 'FILE_CHANGED', message: 'the file changed', hint: 'Again.' }] }) })
    await page.press('Ctrl+Enter')
    expect(said_()).toBe('“dba answers.pdf”: the file changed Again.')
  })
})

describe('files over the page', () => {
  it('says where they would go, and nothing once they are gone', async () => {
    const page = await show(adding())
    const heading = page.the('h1', 'Library')
    const over = drag('dragover', heading, [file('a.pdf')])
    await settled()
    expect(over.defaultPrevented).toBe(true)
    expect(page.text).toContain('Drop to add to acme’s library')
    const leave = (to: Element | null) => {
      const event = new Event('dragleave', { bubbles: true })
      heading.dispatchEvent(Object.defineProperty(event, 'relatedTarget', { value: to }))
      return settled()
    }
    await leave(page.the('button', 'Add files')) // they are over another part of the page
    expect(page.text).toContain('Drop to add to acme’s library')
    await leave(null)
    expect(page.text).not.toContain('Drop to add')
  })

  it('never lets the browser open one in the console’s place', async () => {
    await open('/l/acme/runs')
    const over = drag('dragover', document.body, [file('a.pdf')])
    expect([over.defaultPrevented, over.dataTransfer?.dropEffect]).toEqual([true, 'none']) // and the pointer says so
    expect(drag('drop', document.body, [file('a.pdf')]).defaultPrevented).toBe(true)
  })
})

describe('the page of a file', () => {
  const PDF = of('pdf')
  const pageOf = (one: LibraryFile, more: Answers = {}): Answers => ({ [`${AT}/${one.id}`]: one, [`/api/levels/acme/artifacts/${one.id}`]: { ...said.artifact, artifact: { ...said.artifact.artifact, id: one.id, name: one.title } }, ...more })
  const view = (one: LibraryFile, more: Answers = {}) => open(`/l/acme/library/${encodeURIComponent(one.id)}`, pageOf(one, more))
  const post = (one: LibraryFile, what: string) => `POST ${AT}/${one.id}/${what}`
  const clipped = () => {
    const kept: string[] = []
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: async (text: string) => void kept.push(text) } })
    return kept
  }

  it('says what it is, where it came from, and which documents show it or name it', async () => {
    const page = await view(PDF)
    expect(page.the('h1', 'Number <b>types</b>')).toBeTruthy()
    expect(textOf(page.all('.crumbs')[0])).toBe('Library›PDF')
    expect(page.text).toContain('acme · PDF · 15 B')
    const [uses] = page.all('.uses')
    expect(textOf(uses)).toContain('2 documents name it')
    expect(page.all('.use').map(textOf)).toEqual([
      'Number types to the lakeconcept · shows itWhat a column holds: ![[Number <b>types</b>]] And ![[grants request]], ![[old.csv]], ![[Nobody]].',
      'Why numbersnote · names itSee [[Number <b>types</b>]], then ask.',
    ])
    expect(page.all('.uses mark').map(textOf)).toEqual(['![[Number <b>types</b>]]', '[[Number <b>types</b>]]'])
    expect(page.all('.uses b, h1 b, .embed b')).toEqual([])
    expect(page.text).toContain('Nothing links to it yet.') // those that name it have their own card
    expect(page.link('Open it').getAttribute('href')).toBe('https://docs.example.com/number-types')
    expect(page.link('Open it').getAttribute('rel')).toBe('noopener noreferrer')
    expect(page.link('#orders').getAttribute('href')).toBe('/l/acme/library?tags=orders')
  })

  it('shows a PDF at an address of its own, in the browser’s viewer', async () => {
    const page = await view(PDF)
    const [frame] = page.all<HTMLIFrameElement>('iframe')
    expect(frame?.getAttribute('src')).toBe(`/pdf/acme/${PDF.id}#view=FitH`)
    expect(frame?.hasAttribute('sandbox')).toBe(false) // it would switch the viewer off
    expect(frame?.getAttribute('referrerpolicy')).toBe('no-referrer') // where its links lead hears of no address here
    expect(page.text).toContain('A link in a PDF leaves the console, and the browser asks first.')
    await page.press('Alt+E')
    expect(document.activeElement).toBe(frame)
    expect(page.text).toContain('The keys are the viewer’s now')
  })

  it('asks before the page is left while the focus is in the PDF, and only then', async () => {
    const page = await view(PDF, { [LIST]: said.list })
    expect(asksToStay()).toBe(false)
    await page.press('Alt+E')
    expect(asksToStay()).toBe(true)
    page.button('Rename').focus()
    await settled()
    expect(asksToStay()).toBe(false)
    await page.press('Alt+E')
    await page.click(page.all('.crumbs a')[0] as HTMLElement)
    expect(page.all('iframe')).toEqual([])
    expect(asksToStay()).toBe(false)
  })

  it('offers a PDF as a download, and in a tab, where the browser has no viewer', async () => {
    vi.stubGlobal('navigator', { ...navigator, pdfViewerEnabled: false })
    const page = await view(PDF)
    expect(page.all('iframe')).toEqual([])
    expect(page.text).toContain('This browser shows no PDF inside a page')
    expect(page.button('Download it')).toBeTruthy()
    expect(page.link('Open in a tab').getAttribute('href')).toBe(`/pdf/acme/${PDF.id}`)
    expect(page.link('Open in a tab').getAttribute('rel')).toBe('noopener noreferrer')
  })

  it('downloads the file without leaving the page', async () => {
    const page = await view(PDF)
    const got: string[][] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { got.push([this.getAttribute('href') ?? '', this.download]) })
    await page.press('Alt+S')
    expect(got).toEqual([[`${AT}/${PDF.id}/file?save=1`, 'number-types.pdf']])
  })

  it('draws a picture, in its real size on a press', async () => {
    const page = await view(of('image'))
    const [image] = page.all<HTMLImageElement>('.picture img')
    expect(image?.getAttribute('src')).toBe(`${AT}/${of('image').id}/file`)
    Object.defineProperties(image, { naturalWidth: { value: 1600 }, naturalHeight: { value: 900 } })
    image?.dispatchEvent(new Event('load'))
    await settled()
    expect(page.text).toContain('PNG image · 48 B · 1,600 × 900 pixels')
    await page.press('Alt+E')
    expect(page.all('.picture.real')).toHaveLength(1)
    expect(page.button('Fit it in')).toBeTruthy()
  })

  it('says so when the browser can’t draw one', async () => {
    const page = await view(of('image'))
    page.all('.picture img')[0]?.dispatchEvent(new Event('error'))
    await settled()
    expect(page.text).toContain('The browser can’t draw this picture.')
    expect(page.button('Download it')).toBeTruthy()
  })

  it('shows the start of a text as text, and more on each press', async () => {
    const page = await view(of('text'), { [`${AT}/${of('text').id}/text`]: said.text })
    expect(page.all('.file-lines li')).toHaveLength(24)
    expect(textOf(page.all('.file-lines li')[0])).toBe('1 a column of <b>returns</b>')
    expect(page.all('.file-lines li b')).toEqual([])
    expect(page.text).toContain('Lines 1 to 24 of 60')
    await page.press('Alt+M')
    expect(page.all('.file-lines li')).toHaveLength(60)
    expect(page.text).toContain('That is all of it.')
  })

  it('shows what a line of a text hides, and has it act on nothing', async () => {
    const line = 'pay\u202e001\u202c \u001b[31mred'
    const page = await view(of('text'), { [`${AT}/${of('text').id}/text`]: { lines: [line], cut: 0, whole: true, encoding: 'utf-8', sure: true } })
    expect(textOf(page.all('.file-lines li')[0])).toBe('pay⟨202E⟩001⟨202C⟩ ^[[31mred')
  })

  it('says where the preview of a text stops, and what it leaves out', async () => {
    const page = await view(of('text'), { [`${AT}/${of('text').id}/text`]: { lines: ['one', 'two'], cut: 1, whole: false, encoding: 'cp1252', sure: false } })
    expect(page.text).toContain('The preview stops here. Download it for the rest.')
    expect(page.text).toContain('A line was too long to show whole: the end of it is left out.')
    expect(page.text).toContain('It does not say how its letters are written; this is it as cp1252.')
  })

  it('has its name and its type for any other file', async () => {
    const page = await view(of('other'))
    expect(textOf(page.all('.no-preview')[0])).toContain('There is no preview for a PPTX file.')
    expect(page.of('/text')).toEqual([])
  })

  it('copies what shows it in a document, and its address', async () => {
    const kept = clipped()
    const page = await view(PDF)
    await page.press('Alt+Y')
    await page.press('Alt+U')
    await page.press('Alt+C')
    expect(kept).toEqual(['![[Number <b>types</b>]]', `${location.origin}/l/acme/library/${PDF.id}`])
  })

  it('is renamed, with the documents that name it, and back again', async () => {
    const page = await view(PDF, { [post(PDF, 'rename')]: () => {
      page.answers[`${AT}/${PDF.id}`] = { ...PDF, title: 'Number types' }
      return { ...said.renamed, ...undoneBy(() => { page.answers[`${AT}/${PDF.id}`] = PDF; return {} }) }
    } })
    await page.press('F2')
    await page.fill('Title', ' Number types ')
    await page.press('Enter')
    expect(bodies(page, '/rename')).toEqual([{ to: 'Number types' }])
    expect(notice.value?.text).toBe('“Number <b>types</b>” is called “Number types” now, in the text of 2 documents too (docs.library_rename).')
    expect(focused()).toContain('Rename')
    await page.press('Alt+Z')
    expect(page.the('h1', '').textContent).toContain('Number <b>types</b>')
  })

  it('says at the field that a title is taken, and offers a free one', async () => {
    const { code, message, hint } = said.taken.error
    const page = await view(PDF, {
      [post(PDF, 'rename')]: ({ body }: Asked) => ((body as { to: string }).to === 'whiteboard.png' ? refused(400, code, message, hint ?? '') : said.renamed),
      ...planning(() => ({ free: 'whiteboard (2).png' })),
    })
    await page.press('F2')
    await page.fill('Title', 'whiteboard.png')
    await page.press('Enter')
    expect(notice.value).toBeNull()
    expect(page.the('[role=alert]', message)).toBeTruthy()
    await page.click(page.button('Use “whiteboard (2).png”'))
    const at = document.activeElement as HTMLInputElement
    expect([at.value, at.selectionStart, at.selectionEnd]).toEqual(['whiteboard (2).png', 18, 18]) // the next letter goes on in it
    expect(page.all('.rename .error')).toEqual([])
    await page.press('Enter') // at once: nothing was changed, so there is nothing to wait for
    expect(bodies(page, '/rename').at(-1)).toEqual({ to: 'whiteboard (2).png' })
    await page.press('F2')
    await page.fill('Title', 'other.png')
    await page.press('Enter') // that one was made: a second press right after it is none
    expect(bodies(page, '/rename')).toHaveLength(2)
  })

  it('takes another title while the page still looks what there is after a refusal', async () => {
    const { code, message, hint } = said.taken.error
    const page = await view(PDF, { [post(PDF, 'rename')]: ({ body }: Asked) => ((body as { to: string }).to === 'taken.png' ? refused(400, code, message, hint ?? '') : said.renamed), ...planning(() => ({ free: null })) })
    page.answers[`${AT}/${PDF.id}`] = () => new Promise(() => undefined) // a console that takes its time
    await page.press('F2')
    for (const title of ['taken.png', 'free.png']) {
      await page.fill('Title', title)
      await page.press('Enter')
    }
    expect(bodies(page, '/rename')).toEqual([{ to: 'taken.png' }, { to: 'free.png' }])
  })

  it('takes a title that documents show another file by when its reader means that, and offers no Undo then', async () => {
    const page = await view(PDF, {
      [post(PDF, 'rename')]: ({ body }: Asked) => ((body as { take_over?: boolean }).take_over ? said.renamed : refused(400, 'LIBRARY_FILE_TITLE_SHOWN', '2 documents show another library file by that title', 'If so: --take-over.')),
      ...planning(() => ({ free: 'old (2).csv' })),
    })
    await page.press('F2')
    await page.fill('Title', 'old.csv')
    await page.press('Enter')
    expect(notice.value).toBeNull()
    expect(page.the('[role=alert]', '2 documents show another library file by that title')).toBeTruthy()
    expect(page.button('Use “old (2).csv”')).toBeTruthy()
    await page.click(page.button('Have them show this one'))
    expect(bodies(page, '/rename')).toEqual([{ to: 'old.csv' }, { to: 'old.csv', take_over: true }])
    expect(notice.value).toMatchObject({ text: expect.stringContaining('is called “old.csv” now') })
    expect(page.all('.rename')).toEqual([])
    expect(focused()).toContain('Rename')
    await page.press('Alt+Z') // back under its old title, it would leave them with this file
    expect(bodies(page, '/rename')).toHaveLength(2)
  })

  it('goes to the trash without a question, says what documents show then, and comes back with Undo', async () => {
    let now: LibraryFile = PDF
    const page = await view(PDF, {
      [`${AT}/${PDF.id}`]: () => now,
      [post(PDF, 'delete')]: () => { now = { ...PDF, status: 'trashed', restore_by: said.deleted.restore_by }; return { ...said.deleted, ...undoneBy(() => { now = PDF; return {} }) } },
    })
    await page.press('Alt+U')
    await page.press('Delete')
    expect(notice.value?.text).toBe('Moved “Number <b>types</b>” to the trash: it can be restored for 30 days. 1 document shows it, and says so in its place. (docs.library_delete)')
    expect(page.text).toMatch(/In the trash\. It is kept until 21 Jan \d\d:\d\d, and then goes for good\./)
    expect(page.text).toContain('The document that shows it has this in its place:')
    expect(page.text).toMatch(/“Number <b>types<\/b>” is in the trash until 21 Jan \d\d:\d\d\./)
    expect(page.all('iframe')).toEqual([])
    expect(focused()).toContain('Restore')
    await page.press('Alt+Z')
    expect(page.all('iframe')).toHaveLength(1)
    await later(500) // two quick presses are one
    await page.press('Delete') // with the menu shut
    expect(page.all('iframe')).toEqual([])
    await page.press('Alt+Z')
    expect(page.all('iframe')).toHaveLength(1)
  })

  it('comes back from the trash under another title when its own is taken', async () => {
    const old = of('trashed')
    let now: LibraryFile = old
    const page = await view(old, {
      [`${AT}/${old.id}`]: () => now,
      [post(old, 'restore')]: ({ body }: Asked) => {
        if (!(body as { as_?: string }).as_) return refused(400, 'LIBRARY_FILE_EXISTS', 'another library file has that title', 'Name another.')
        now = { ...old, status: 'active', title: 'old (2).csv' }
        return { id: old.id }
      },
      ...planning(() => ({ free: 'old (2).csv' })),
    })
    await page.press('Alt+W')
    expect(page.the('[role=alert]', 'another library file has that title')).toBeTruthy()
    await page.click(page.button('Use “old (2).csv”'))
    await page.press('Enter')
    expect(bodies(page, '/restore')).toEqual([{}, { as_: 'old (2).csv' }])
    expect(notice.value?.text).toBe('“old (2).csv” is back (docs.library_restore).')
    expect(page.the('h1', 'old (2).csv')).toBeTruthy()
  })

  it('comes back in place of another that documents show, when its reader means that', async () => {
    const old = of('trashed')
    let now: LibraryFile = old
    const page = await view(old, {
      [`${AT}/${old.id}`]: () => now,
      [post(old, 'restore')]: ({ body }: Asked) => {
        if (!(body as { take_over?: boolean }).take_over) return refused(400, 'LIBRARY_FILE_TITLE_SHOWN', '2 documents show another library file by that title', 'If so: --take-over.')
        now = { ...old, status: 'active' }
        return { id: old.id }
      },
      ...planning(() => ({ free: 'old (2).csv' })),
    })
    await page.press('Alt+W')
    expect(page.the('[role=alert]', '2 documents show another library file by that title')).toBeTruthy()
    expect(page.button('Use “old (2).csv”')).toBeTruthy()
    await page.click(page.button('Have them show this one'))
    expect(bodies(page, '/restore')).toEqual([{}, { as_: old.title, take_over: true }])
    expect(notice.value?.text).toBe('“old.csv” is back (docs.library_restore).')
    expect(page.text).not.toContain('Have them show this one')
  })

  it('is archived and back with one key each', async () => {
    let now: LibraryFile = PDF
    const page = await view(PDF, {
      [`${AT}/${PDF.id}`]: () => now,
      [`POST /api/levels/acme/artifacts/${PDF.id}/status`]: ({ body }: Asked) => { now = { ...PDF, status: (body as { status: string }).status }; return { ...REAL.changed, undo: 'R' } },
    })
    await page.press('Alt+U')
    await page.click(page.button('Archive'))
    expect(notice.value?.text).toContain('Archived “Number <b>types</b>”: it leaves the list, and the documents that name it still show it')
    expect(page.text).toContain('Archived. It is out of the list; the documents that name it still show it.')
    expect(page.all('iframe')).toHaveLength(1)
    await page.press('Alt+U')
    expect(page.button('Unarchive')).toBeTruthy()
  })

  it('leads to the newer one that took its place, and still shows this one', async () => {
    const artifact = { ...said.artifact, superseded_by: { id: 'NEWER', name: 'Number types, 2nd', type: 'library_file' } }
    const page = await view({ ...PDF, status: 'superseded' }, { [`/api/levels/acme/artifacts/${PDF.id}`]: artifact })
    expect(page.link('Number types, 2nd').getAttribute('href')).toBe('/l/acme/library/NEWER')
    expect(page.text).toContain('Documents that name this one still show this one.')
    expect(page.all('iframe')).toHaveLength(1)
  })

  it('keeps its source when the field is left, and puts it back on Esc', async () => {
    let now: LibraryFile = PDF
    const page = await view(PDF, { [`${AT}/${PDF.id}`]: () => now, [post(PDF, 'source')]: () => { now = { ...PDF, source: 'By mail' }; return { ...said.sourced, was: PDF.source } } })
    const field = () => page.all<HTMLInputElement>('input[aria-label="Source"]')[0] as HTMLInputElement
    await page.press('Alt+O')
    await page.fill('Source', 'nothing')
    await page.press('Escape', field())
    expect(field().value).toBe(PDF.source)
    await page.fill('Source', ' By mail ')
    expect(asksToStay()).toBe(true)
    await later(10_000) // the page asks again: what is typed stays
    expect(field().value).toBe(' By mail ')
    field().blur()
    await settled()
    expect(bodies(page, '/source')).toEqual([{ source: 'By mail' }])
    expect(notice.value?.text).toBe('The source of “Number <b>types</b>” is “By mail” now (docs.library_set_source).')
    expect(field().value).toBe('By mail')
    expect(asksToStay()).toBe(false)
  })

  it('says of a source that a terminal gave another one meanwhile', async () => {
    const page = await view(PDF, { [post(PDF, 'source')]: { ...said.sourced, was: 'What the terminal <b>says</b>' } })
    await page.fill('Source', 'By mail')
    await page.press('Enter')
    expect(notice.value?.text).toBe('The source of “Number <b>types</b>” is “By mail” now (docs.library_set_source). It was changed meanwhile: it was “What the terminal <b>says</b>”.')
  })

  const field = (page: Awaited<ReturnType<typeof view>>, label: string) => page.all<HTMLInputElement>(`input[aria-label="${label}"]`)[0] as HTMLInputElement
  it('keeps a source that is typed while it gets another title', async () => {
    let renamed = (): void => undefined
    const page = await view(PDF, { [post(PDF, 'rename')]: () => new Promise((done) => { renamed = () => done(said.renamed) }), [post(PDF, 'source')]: said.sourced })
    await page.press('F2')
    await page.fill('Title', 'Types')
    await page.press('Enter', field(page, 'Title'))
    await page.fill('Source', 'By mail')
    field(page, 'Source').blur()
    await settled()
    expect(bodies(page, '/source')).toEqual([])
    renamed()
    await settled()
    expect(bodies(page, '/source')).toEqual([{ source: 'By mail' }])
  })
  it('leaves a source that was refused in its field, and says why', async () => {
    const page = await view(PDF, { [post(PDF, 'source')]: () => refused(400, 'SECRET_IN_TEXT', 'the source holds a password', 'Leave it out.') })
    await page.fill('Source', 'https://me:word@example.com')
    field(page, 'Source').blur()
    await settled()
    expect(notice.value).toMatchObject({ failed: true, text: 'the source holds a password' })
    expect(field(page, 'Source').value).toBe('https://me:word@example.com')
    expect(asksToStay()).toBe(true)
    await page.press('Escape', field(page, 'Source'))
    expect([field(page, 'Source').value, asksToStay()]).toEqual([PDF.source, false])
  })

  it('keeps a source that was typed when the page is left', async () => {
    const page = await view(PDF, { [post(PDF, 'source')]: said.sourced, [LIST]: said.list })
    await page.fill('Source', 'By mail')
    await page.click(page.all('.crumbs a')[0] as HTMLElement)
    expect(bodies(page, '/source')).toEqual([{ source: 'By mail' }])
  })

  it('makes no address out of a source that is none', async () => {
    const page = await view({ ...PDF, source: 'javascript:alert(1)' })
    expect(page.all('.details a').map(textOf)).toEqual(['#orders: every file with this tag'])
  })

  it('is read-only when it is personal’s', async () => {
    const page = await view(of('personal'), { [`${AT}/${encodeURIComponent(of('personal').id)}`]: of('personal'), [`${AT}/${encodeURIComponent(of('personal').id)}/text`]: said.text })
    expect(page.text).toContain('Personal · read-only in acme. Documents here can show it with ![[personal:Merge by key]]')
    expect(page.link('Open in Personal').getAttribute('href')).toBe(`/l/personal/library/${of('personal').id.replace('personal:', '')}`)
    expect(page.button('Rename').getAttribute('aria-disabled')).toBe('true')
    expect(page.all('input[aria-label="Source"]')).toEqual([])
    await page.press('Alt+U')
    expect(page.button('Move to the trash').getAttribute('aria-disabled')).toBe('true')
  })

  it('says that it is gone', async () => {
    const { code, message, hint } = said.page.none.error
    const page = await view(PDF, { [`${AT}/${PDF.id}`]: refused(404, code, message, hint ?? '') })
    expect(page.text).toContain('This file is not in the library any more')
    expect(page.all('[role=alert]')).toEqual([])
  })

  it('warns when the file is no longer the one that was added', async () => {
    const page = await view({ ...PDF, changed: true })
    expect(page.text).toContain('It is not as it was added. Something outside toft changed it')
  })

  describe('that is missing', () => {
    const lost = of('missing')
    const mend = async (more: Answers = {}) => {
      const page = await view(lost, more)
      await page.press('Alt+F')
      return page
    }

    it('says where it was, what is safe, and how it comes back', async () => {
      const kept = clipped()
      const page = await view(lost)
      const [card] = page.all('.missing')
      expect(textOf(card)).toContain(`The file of “Grants request” is not where toft keeps itLooked for ${lost.path}.`)
      expect(textOf(card)).toContain('give toft the same file again, 16 B.')
      expect(page.text).toContain('The file of “Grants request” is missing. Open it')
      expect(page.button('Download').getAttribute('aria-disabled')).toBe('true')
      expect(page.all('.preview')).toEqual([])
      await page.click(page.button('Copy the command'))
      expect(kept).toEqual([`toft --tenant acme docs library-put-back ${lost.id} FILE`])
    })

    it('takes the same file again', async () => {
      let now: LibraryFile = lost
      const page = await mend({ [`${AT}/${lost.id}`]: () => now, [`POST ${AT}/send`]: () => { now = { ...lost, missing: false }; return said.given_back } })
      await pick(page, file('signed.pdf', 'as it was'))
      await page.press('Ctrl+Enter')
      expect(bodies(page, '/library/send')).toEqual([{ name: 'signed.pdf', confirm: true, file: lost.id, bytes: 'as it was' }])
      expect(page.all('dialog')).toEqual([])
      expect(notice.value?.text).toBe('“Grants request” has its file again (docs.library_put_back).')
      expect(page.all('.missing')).toEqual([])
    })

    it('refuses another one with both sizes, and offers to add that as one of its own', async () => {
      const { code, message, hint } = said.another.error
      const page = await mend({ ...planning(), [`POST ${AT}/send`]: refused(400, code, message, hint ?? '') })
      await pick(page, file('other.pdf'))
      await page.press('Ctrl+Enter')
      expect(page.the('dialog', 'Give “Grants request” its file again').textContent).toContain('it holds 15 B, and the missing one held 16 B')
      expect(page.button('Give it this file').getAttribute('aria-disabled')).toBe('true')
      await page.click(page.button('Add it as a file of its own'))
      expect(textOf(page.all('.to-add')[0])).toContain('PDF')
      expect(page.all<HTMLInputElement>('.to-add input')[0]?.value).toBe('other.pdf')
    })

    it('takes it from a path, and says how far it is', async () => {
      const at = '/api/levels/acme/started/S'
      const page = await mend({ [`POST ${AT}/look`]: said.looked, [post(lost, 'put-back')]: { started: 'S' }, [at]: { ended: false, progress: { done: 4, total: 17 }, warnings: [] } })
      await page.fill('or a path on this computer', '/home/me/dba answers.pdf')
      await page.press('Enter')
      await page.press('Ctrl+Enter')
      expect(bodies(page, '/put-back')).toEqual([{ confirm: true, mode: 'copy', once: expect.any(String), path: '/home/me/dba answers.pdf' }])
      expect(page.all<HTMLProgressElement>('dialog progress')[0]?.value).toBe(4)
      page.answers[at] = { ended: true, progress: null, report: said.given_back, errors: null, warnings: [] }
      await later(1000)
      expect(page.all('dialog')).toEqual([])
    })

    it('stops the file when the form is closed', async () => {
      const page = await mend({ [`POST ${AT}/send`]: () => new Promise(() => undefined) })
      await pick(page, file('signed.pdf'))
      await page.press('Ctrl+Enter')
      await page.press('Escape')
      expect(page.sent[0]?.stopped).toBe(true)
      expect(notice.value).toBeNull()
      expect(page.all('dialog')).toEqual([])
      await page.click(page.button('Give the file'))
      await pick(page, file('signed.pdf'))
      await page.press('Ctrl+Enter')
      page.sent[1]?.all()
      await page.press('Escape')
      expect(notice.value?.text).toMatch(/ may be given its file or not: it was stopped once all of it had gone/)
    })
  })
})
