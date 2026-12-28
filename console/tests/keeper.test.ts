// What keeps the text of a document while it is written (`keeper.ts`): no letter is lost, none is
// written over, and nothing takes the place of a text without a word.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import { failing } from '../src/poll'
import { findKeeper, type Keeper, keepers, keepText } from '../src/screens/documents/keeper'
import { leaveAll } from '../src/sending'
import { type Piece, pieceOf, sumOf } from '../src/screens/documents/piece'
import type { Document } from '../src/screens/documents/shapes'

const DOCUMENTS = '/api/levels/acme/documents/'
const AT = `${DOCUMENTS}D`

interface Body { text?: string; base?: number; writer?: string | null; number?: number; name?: string; title?: string; pieces?: Piece[] }

/** `docs` as it writes (plugins/docs/src/toft_docs/writing.py), for one document. */
class Server {
  text = 'one'
  edit = 1
  writer: string | null = null
  number = 0
  versions = ['one']
  draft = false
  asked: { path: string; body: Body; init: RequestInit }[] = []
  /** What happens to the next requests before they are answered. */
  before: ((path: string) => Promise<Response | undefined> | undefined)[] = []
  fail: { status: number; code: string } | 'down' | null = null
  /** What toft changed in its text by itself: which change that was, and how. An undo and what it
   * undoes are nothing to a text from before both (`toft_docs.meanwhile`). */
  own: { edit: number; to: (text: string) => string; renamed: boolean; undoes?: number }[] = []

  shown = (): Document => ({
    id: 'D', title: 'Plan', kind: 'note', fields: {}, own_fields: {}, tags: [], description: null, level: 'tenant', read_only: false,
    status: 'active', restore_by: null, created_at: '', updated_at: '', version: this.draft ? null : this.versions.length,
    latest: this.versions.length, versions: this.versions.length, draft: this.draft, draft_at: null, edit: this.edit, place: null, text: this.text, renamed: this.own.at(-1)?.edit === this.edit && !!this.own.at(-1)?.renamed,
  })
  /** Someone else's text: a notebook's, another page's. */
  elsewhere(text: string, writer: string | null = null) {
    Object.assign(this, { text, edit: this.edit + 1, writer, number: 1, draft: true })
  }
  /** What it links to has another title: its text says that one, as a version. */
  rename(was: string, now: string) {
    this.change((text) => text.replaceAll(`[[${was}]]`, `[[${now}]]`), true)
  }
  /** A line is carried over into it; which change that is. */
  carry(line: string): number {
    return this.change((text) => (text.includes(`${line}\n`) ? text : `${line}\n${text}`), false)
  }
  /** And taken out again. */
  undo(line: string, undoes: number) {
    this.change((text) => text.replace(`${line}\n`, ''), false, undoes)
  }
  change(to: (text: string) => string, renamed: boolean, undoes?: number): number {
    this.text = to(this.text)
    this.edit += 1
    this.own.push({ edit: this.edit, to, renamed, undoes })
    this.cut()
    return this.edit
  }
  put({ text: given = '', base, writer = null, number = 0 }: Body) {
    const mine = writer !== null && writer === this.writer
    if (mine && number <= this.number) return { kept: this.text === given }
    let text = given
    const from = base ?? this.edit
    const since = this.own.filter(({ edit }) => edit > from)
    if (since.length && (mine || from + since.length === this.edit)) {
      const both = new Set(since.flatMap(({ edit, undoes }) => (since.some((one) => one.edit === undoes) ? [edit, undoes] : [])))
      for (const { edit, to } of since) if (!both.has(edit)) text = to(text)
      base = this.edit
    }
    if (!mine && text !== this.text && base !== undefined && base !== this.edit) return { stale: true as const }
    if (!mine && base === undefined && this.draft && text !== this.text) this.cut()
    if (text !== this.text) Object.assign(this, { text, edit: this.edit + 1, writer, draft: true })
    if (writer) Object.assign(this, { writer, number })
    return { kept: true, ...(text === given ? {} : { text, renamed: since.every(({ renamed }) => renamed) }) }
  }
  cut() {
    if (this.text !== this.versions.at(-1)) this.versions.push(this.text)
    this.draft = false
  }
  fetch = async (path: string, init: RequestInit = {}): Promise<Response> => {
    const body = init.body ? JSON.parse(String(init.body)) : {}
    this.asked.push({ path: path.replace(AT, ''), body, init })
    const first = await this.before.shift()?.(path)
    if (first) return first
    init.signal?.throwIfAborted()
    if (this.fail === 'down') throw new TypeError('Failed to fetch')
    if (this.fail) return this.refuse(this.fail.status, this.fail.code)
    return this.answer(path.replace(AT, ''), body)
  }
  refuse = (status: number, code: string) => new Response(JSON.stringify({ error: { code, message: `no: ${code}`, hint: 'Do this.' } }), { status })
  made: string[] = []
  answer(path: string, body: Body): Response {
    const say = (said: object) => new Response(JSON.stringify(said))
    if (path === `${DOCUMENTS}new`) {
      this.made.push(body.text ?? '')
      return say({ id: 'NEW', title: body.title, kind: 'note', version: 1, bytes: 1, edit: 1 })
    }
    if (path === `${DOCUMENTS}NEW/draft`) {
      this.made.push(body.text ?? '')
      return say({ kept: true, edit: this.made.length, draft: true, draft_at: null, latest: 1 })
    }
    if (path === `${DOCUMENTS}NEW/save`) return say({ kept: true, new: true, version: 2, name: null, edit: this.made.length })
    const about = () => ({ edit: this.edit, draft: this.draft, draft_at: null, latest: this.versions.length })
    if (path === '') return say(this.shown())
    if (path === '/aside') {
      const theirs = this.text
      this.cut()
      this.versions.push(body.text ?? '', theirs)
      return say({ mine: this.versions.length - 1, theirs: this.versions.length, edit: this.edit })
    }
    let merged = {}
    if (body.text !== undefined) {
      const did = this.put(body)
      if (did.stale) return this.refuse(409, 'DRAFT_STALE')
      if (path === '/draft' || !did.kept) return say({ ...did, ...about() })
      merged = did
    }
    this.cut()
    return say({ ...merged, kept: true, new: true, version: this.versions.length, name: body.name ?? null, ...about() })
  }
  of = (path: string) => this.asked.filter((one) => one.path === path)
}

let server: Server
let text: string
beforeEach(() => {
  vi.useFakeTimers({ now: new Date('2026-12-22T15:00:00Z') })
  server = new Server()
  text = server.text
  vi.stubGlobal('fetch', server.fetch)
})
afterEach(async () => {
  server.fail = null
  for (const keeper of [...keepers]) keeper.leave()
  await later(200_000)
  expect(keepers.size, 'each keeper ends when its text is kept').toBe(0)
  expect(failing.size).toBe(0)
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
const neverAnswers = () => new Promise<undefined>((_, reject) => {
  server.asked.at(-1)?.init.signal?.addEventListener('abort', () => reject(new DOMException('', 'AbortError')))
})
const later = (ms: number) => vi.advanceTimersByTimeAsync(ms)

function open(): Keeper {
  const keeper = findKeeper('acme', 'D') ?? keepText({ level: 'acme', document: server.shown(), versionAfter: () => 60 })
  text = keeper.text()
  keeper.attach({ text: () => text, show: (other) => { text = other } })
  return keeper
}
function type(keeper: Keeper, more: string) {
  text += more
  keeper.typed()
}

it('what is typed is a draft within seconds, also while the writing goes on', async () => {
  const keeper = open()
  for (let i = 0; i < 10; i += 1) {
    type(keeper, 'x')
    await later(500)
  }
  expect(server.text.length).toBeGreaterThanOrEqual(3 + 7)
  expect(server.of('/draft').length).toBeLessThanOrEqual(3)
  await later(3000)
  expect([server.text, keeper.state.phase]).toEqual([text, 'kept'])
  const [first, second] = server.of('/draft')
  expect(first?.body.writer).toBe(second?.body.writer)
  expect(second?.body.number).toBeGreaterThan(first?.body.number ?? 0)
  expect([first?.body.base, second?.body.base]).toEqual([1, 2])
})

it('a version is kept once the writer pauses, and only when there is something to keep', async () => {
  const keeper = open()
  await later(300_000)
  expect(server.asked).toEqual([])
  type(keeper, ' two')
  await later(30_000)
  type(keeper, ' three')
  await later(59_000)
  expect(server.versions).toEqual(['one'])
  await later(2000)
  expect(server.versions).toEqual(['one', 'one two three'])
  await later(300_000)
  expect(server.of('/save').length).toBe(1)
})

it('a page that is left keeps a version, and its text until the server has it', async () => {
  const keeper = open()
  type(keeper, ' two')
  keeper.leave()
  await later(0)
  expect([server.versions, keepers.size]).toEqual([['one', 'one two'], 0])

  const other = open()
  type(other, ' three')
  server.fail = 'down'
  other.leave()
  await later(1000)
  expect(server.text).toBe('one two')
  expect([...failing.values()].map(({ failure }) => failure.message)).toEqual([expect.stringContaining('“Plan”')])
  text = 'nothing of the page is there any more'
  server.fail = null
  await later(20_000)
  expect(server.versions).toEqual(['one', 'one two', 'one two three'])
  expect([failing.size, keepers.size]).toEqual([0, 0])
})

it('a page that comes back to a text that is not kept yet goes on with it', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.fail = 'down'
  keeper.leave()
  await later(5000)
  const back = open()
  expect(back).toBe(keeper)
  expect(text).toBe('one two')
  expect(failing.size).toBe(0) // the page itself says it now
  expect(back.state.failure?.code).toBe('CONSOLE_STOPPED')
  type(back, ' three')
  server.fail = null
  await later(20_000)
  expect(server.text).toBe('one two three')
})

it('a page that comes back while the last text is on its way has the same keeper to the end', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.before.push(async () => { await new Promise((ok) => setTimeout(ok, 300)); return undefined })
  keeper.leave()
  await later(100)
  const back = findKeeper('acme', 'D')
  expect(back).toBe(keeper)
  back?.stay({}) // the page is there, its editor not yet
  await later(500)
  expect([keeper.ended(), server.text]).toEqual([false, 'one two'])
  keeper.attach({ text: () => text, show: (other) => { text = other } })
  type(keeper, ' three')
  await later(3000)
  expect(server.text).toBe('one two three')
})

it('a server that is gone for a while gets all that was typed meanwhile', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.fail = 'down'
  await later(3000)
  expect(keeper.state).toMatchObject({ phase: 'failing', failure: { code: 'CONSOLE_STOPPED' } })
  type(keeper, ' three')
  await later(60_000)
  const tries = server.of('/draft').length
  expect(tries).toBeGreaterThan(3)
  expect(tries).toBeLessThan(12)
  expect(server.of('/save').length).toBe(0)
  server.fail = null
  await later(16_000)
  expect([server.text, keeper.state.phase, keeper.state.failure]).toEqual(['one two three', 'kept', null])
})

it('a draft whose answer was lost is sent again, and takes the place of itself', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.before.push(async (path) => { // it came, and its answer didn't
    server.answer(path.replace(AT, ''), server.asked.at(-1)?.body ?? {})
    throw new TypeError('Failed to fetch')
  })
  await later(2100)
  expect([server.text, keeper.state.phase]).toEqual(['one two', 'failing'])
  type(keeper, ' three')
  await later(10_000)
  expect([server.text, keeper.state.phase, keeper.state.apart]).toEqual(['one two three', 'kept', null])
})

it('a text that was taken back after its answer was lost is taken back there too', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.before.push(async (path) => {
    server.answer(path.replace(AT, ''), server.asked.at(-1)?.body ?? {})
    throw new TypeError('Failed to fetch')
  })
  await later(2100)
  text = 'one'
  keeper.typed()
  await later(10_000)
  expect([server.text, keeper.state.phase]).toEqual(['one', 'kept'])
})

it('a server that takes long is waited for, and the page says so', async () => {
  const keeper = open()
  let go = () => {}
  server.before.push(() => new Promise((resolve) => { go = () => resolve(undefined) }))
  type(keeper, ' two')
  await later(2100)
  type(keeper, ' three')
  expect(keeper.state.phase).toBe('sending')
  await later(10_000)
  expect(keeper.state).toMatchObject({ phase: 'failing', failure: { code: 'NOT_ANSWERED' } })
  expect(server.of('/draft').length).toBe(1) // one at a time: no older text can come after a newer one
  go()
  await later(20_000)
  expect([server.text, keeper.state.phase]).toEqual(['one two three', 'kept'])
})

it('one that never answers is given up, and the text sent again', async () => {
  const keeper = open()
  server.before.push(neverAnswers)
  type(keeper, ' two')
  await later(120_000)
  expect([server.text, keeper.state.phase]).toEqual(['one two', 'kept'])
})

it('a text that was written elsewhere is shown when nothing here waits', async () => {
  const keeper = open()
  server.elsewhere('theirs')
  expect(keeper.seen(server.shown())).toBe(true)
  expect(text).toBe('theirs')
  expect(keeper.seen(server.shown())).toBe(false)
  type(keeper, ' and mine')
  await later(3000)
  expect([server.text, server.versions]).toEqual(['theirs and mine', ['one']])
})

describe('a change of toft’s own that comes with the answer to a draft, while more is typed', () => {
  const LINE = '- [ ] Ask Ana'
  /** What was typed is sent, and as the answer is on its way more is typed; then a version of it is
   * asked for. The change is in neither text that was typed. */
  async function saved(keeper: Keeper) {
    server.before.push(async () => { type(keeper, ' three'); return undefined })
    await keeper.keepVersion('named')
    await later(3000)
  }
  it('is in the next text too, after a version: a line', async () => {
    const keeper = open()
    type(keeper, ' two')
    server.carry(LINE)
    await saved(keeper)
    expect([server.text, text]).toEqual(Array(2).fill(`${LINE}\none two three`))
  })
  it('a line that was taken out', async () => {
    const line = server.carry(LINE)
    const keeper = open()
    type(keeper, ' two')
    server.undo(LINE, line)
    await saved(keeper)
    expect([server.text, text]).toEqual(Array(2).fill('one two three'))
  })
  it('another title', async () => {
    Object.assign(server, { text: 'See [[Old]].', versions: ['See [[Old]].'] })
    const keeper = open()
    type(keeper, ' two')
    server.rename('Old', 'New')
    await saved(keeper)
    expect([server.text, text]).toEqual(Array(2).fill('See [[New]]. two three'))
  })
  it('and of a long text that is closed then', async () => {
    const long = 'long '.repeat(2000)
    Object.assign(server, { text: long, versions: [long] })
    const keeper = open()
    type(keeper, 'two')
    server.change((was) => `${was}\n${LINE}`, false)
    server.before.push(async () => { type(keeper, ' three'); return undefined }, () => new Promise(() => {}))
    keeper.keepVersion('named').catch(() => {})
    await later(1)
    const { body } = keeper.closing(1000) as { body: Body }
    keeper.drop()
    // the pieces make the page's own text of the one there is; that lacks the line, and says so
    expect([body.pieces?.length, body.base]).toEqual([1, 1])
  })
  it('however late, lost or swapped the answers are', async () => {
    for (let seed = 1; seed <= 150; seed += 1) await atRandom(seed)
  })
})

/** Types, versions, looks, and changes of toft's own in any order, with answers that come late or
 * never: every word typed is there once, as is each line that was not taken out, and the title. */
async function atRandom(seed: number) {
  let state = seed
  const chance = (n: number) => {
    state = (state * 1103515245 + 12345) % 2147483648
    return Math.floor(state / 65536) % n
  }
  server = new Server()
  vi.stubGlobal('fetch', server.fetch)
  Object.assign(server, { text: 'See [[T0]].', versions: ['See [[T0]].'] })
  const keeper = keepText({ level: 'acme', document: server.shown(), versionAfter: () => 3 })
  text = keeper.text()
  keeper.attach({ text: () => text, show: (other) => { text = other } })
  let words = ''
  let titles = 0
  let lines: { line: string; edit: number }[] = []
  const slow: Server['before'][number] = async () => {
    const [late, lost] = [chance(4), chance(6) === 0]
    if (lost) { // no answer comes, though it does what is asked, or will: maybe after the next one
      const asked = server.asked.at(-1)
      const does = () => { server.answer(asked?.path ?? '', asked?.body ?? {}) }
      if (late) setTimeout(does, late * 1500)
      else does()
      throw new TypeError('Failed to fetch')
    }
    await later_(late * 700)
    return undefined
  }
  const later_ = (ms: number) => new Promise<void>((done) => { setTimeout(done, ms) })
  for (let step = 0; step < 40; step += 1) {
    while (server.before.length < 3) server.before.push(slow)
    const what = chance(9)
    if (what < 4) {
      const word = ` w${step}`
      words += word
      type(keeper, word)
    } else if (what === 4) {
      const line = `- [ ] line ${step}`
      lines = [{ line, edit: server.carry(line) }, ...lines]
    } else if (what === 5 && lines.length) {
      const [gone] = lines.splice(chance(lines.length), 1)
      if (gone) server.undo(gone.line, gone.edit)
    } else if (what === 6) {
      server.rename(`T${titles}`, `T${titles + 1}`)
      titles += 1
    } else if (what === 7) keeper.keepVersion(`v${step}`).catch(() => {})
    else keeper.seen(server.shown())
    await later(chance(5) * 400)
  }
  server.before = []
  await later(60_000)
  keeper.seen(server.shown())
  keeper.drop()
  const should = `${lines.map(({ line }) => `${line}\n`).join('')}See [[T${titles}]].${words}`
  expect([seed, server.text, text, keeper.state.phase]).toEqual([seed, should, should, 'kept'])
}

describe('lines carried over into the text', () => {
  it('are put in what was typed meanwhile, and are no rename and no text of someone else', async () => {
    const keeper = open()
    const was = text
    type(keeper, ' typed')
    server.carry('- [ ] Ask Ana')
    keeper.seen(server.shown())
    await later(3000)
    expect([server.text, text]).toEqual(Array(2).fill(`- [ ] Ask Ana\n${was} typed`))
    expect([keeper.state.carries, keeper.state.renames, keeper.state.apart]).toEqual([1, 0, null])
    type(keeper, ' on')
    await later(3000)
    expect(server.text).toBe(`- [ ] Ask Ana\n${was} typed on`)
  })
  it('are just shown where nothing was typed since', () => {
    const keeper = open()
    server.carry('- [ ] Ask Ana')
    expect(keeper.seen(server.shown())).toBe(true)
    expect(text).toContain('Ask Ana')
  })
})

describe('a line that became a task while it was typed in', () => {
  const LINK = '[[task:Ask|task]]'
  it('is told when toft can not say which line has the link, with what to type', async () => {
    const keeper = open()
    type(keeper, ' typed')
    server.before.push(async () => new Response(JSON.stringify({ kept: true, edit: 3, draft: true, draft_at: '', latest: 2, unplaced: [LINK] })))
    await later(3000)
    expect(notice.value).toMatchObject({ failed: true, hint: `Type ${LINK} behind the line.` })
    expect(notice.value?.text).toContain('has no link to it')
    expect([keeper.state.phase, keeper.state.carries]).toEqual(['kept', 0]) // the text is what was typed
  })
})

describe('a rename of what the text links to', () => {
  const begin = (its = 'See [[Old]].') => {
    Object.assign(server, { text: its, versions: [its] })
    return open()
  }
  it('is shown in the text, and is no text of someone else', () => {
    const keeper = begin()
    server.rename('Old', 'New')
    expect(keeper.seen(server.shown())).toBe(false)
    expect([text, keeper.state.renames, keeper.state.phase]).toEqual(['See [[New]].', 1, 'kept'])
  })
  it('that comes while the writer types is put in what was typed', async () => {
    const keeper = begin()
    type(keeper, ' More.')
    server.rename('Old', 'New')
    keeper.seen(server.shown())
    expect(text).toBe('See [[Old]]. More.')
    await later(3000)
    expect([server.text, text, keeper.state.renames, keeper.state.apart]).toEqual(['See [[New]]. More.', 'See [[New]]. More.', 1, null])
    await later(70_000)
    expect(server.versions).toEqual(['See [[Old]].', 'See [[New]].', 'See [[New]]. More.'])
    expect(keeper.state.phase).toBe('kept')
  })
  it('is put in what was typed since that was sent too, and nothing typed is lost', async () => {
    const keeper = begin()
    type(keeper, ' A')
    server.rename('Old', 'New')
    server.before.push(async () => { type(keeper, ' and [[Old]]'); return undefined }) // as it is on its way
    await later(3000)
    expect(text).toBe('See [[Old]]. A and [[Old]]')
    expect(server.text).toBe('See [[New]]. A')
    await later(3000)
    expect([server.text, text]).toEqual(['See [[New]]. A and [[New]]', 'See [[New]]. A and [[New]]'])
    type(keeper, ' on')
    await later(3000)
    expect([server.text, server.versions.length]).toEqual(['See [[New]]. A and [[New]] on', 2])
  })
  it('is put in a version that is asked for', async () => {
    const keeper = begin()
    await keeper.keepVersion('first')
    type(keeper, ' B')
    server.rename('Old', 'New')
    await keeper.keepVersion('second')
    expect([server.versions.at(-1), text]).toEqual(['See [[New]]. B', 'See [[New]]. B'])
  })
  it('and someone else’s text since then is one: both are kept', async () => {
    const keeper = begin()
    type(keeper, ' mine')
    server.rename('Old', 'New')
    server.elsewhere('theirs')
    await later(3000)
    expect([server.text, text, keeper.state.phase]).toEqual(['theirs', 'See [[Old]]. mine', 'apart'])
    expect(server.versions).toContain('See [[Old]]. mine')
  })
})

it('and never in place of what was typed', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  expect(keeper.seen(server.shown())).toBe(false)
  expect(text).toBe('one mine')
  await later(3000)
  // each is safe: theirs is the document's, and mine a version of its own
  expect(server.text).toBe('theirs')
  expect(server.versions).toEqual(['one', 'theirs', 'one mine', 'theirs'])
  expect(keeper.state).toMatchObject({ phase: 'apart', apart: { mine: 3, theirs: 4 } })
  expect(text).toBe('one mine')
  type(keeper, ' and more')
  await later(5000)
  expect(server.text).toBe('theirs') // nothing is sent until the writer says which
  await keeper.takeMine()
  expect([server.text, server.versions.at(-1), text]).toEqual(['one mine and more', 'one mine and more', 'one mine and more'])
  expect(keeper.state).toMatchObject({ phase: 'kept', apart: null })
  type(keeper, '!')
  await later(3000)
  expect(server.text).toBe('one mine and more!')
})

it('taking the other text keeps this one as a version', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  type(keeper, ' and more')
  await keeper.takeTheirs()
  expect([text, server.text]).toEqual(['theirs', 'theirs'])
  expect(server.versions).toContain('one mine and more')
  expect(keeper.state).toMatchObject({ phase: 'kept', apart: null })
  type(keeper, '!')
  await later(3000)
  expect(server.text).toBe('theirs!')
})

it('and what is typed as the other one is asked for goes into that version too', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  server.before = [async (path) => { if (path === AT) type(keeper, ' and more'); return undefined }]
  await keeper.takeTheirs()
  expect([text, server.text]).toEqual(['theirs', 'theirs'])
  expect(server.versions).toContain('one mine and more')
})

it('each page writes under a name that no other has, kept nowhere', async () => {
  const names = new Set<string>()
  for (let page = 1; page <= 3; page += 1) {
    const keeper = open()
    type(keeper, `${page}`)
    await later(2500)
    names.add(server.of('/draft').at(-1)?.body.writer ?? '')
    keeper.leave()
    await later(5000)
    expect(keepers.size).toBe(0)
  }
  expect([...names].map((name) => /^[0-9a-f-]{36}$/.test(name))).toEqual([true, true, true])
  expect([window.localStorage.length, window.sessionStorage.length]).toEqual([0, 0])
})

it('takes no other text while its own is being kept', async () => {
  const keeper = open()
  let shows: boolean | undefined
  type(keeper, ' mine')
  server.before = [async () => undefined, async (path) => {
    expect(path).toBe(`${AT}/save`)
    shows = keeper.seen({ ...server.shown(), edit: 9, text: 'theirs' })
    return undefined
  }]
  await keeper.keepVersion('named')
  expect([shows, text]).toEqual([false, 'one mine'])
  expect(keeper.seen({ ...server.shown(), edit: 9, text: 'theirs' })).toBe(true)
  expect(text).toBe('theirs')
})

it('the browser is asked to stay by a page with a text, and by no other', async () => {
  const listening = new Set<string>()
  const [add, remove] = [window.addEventListener, window.removeEventListener]
  vi.spyOn(window, 'addEventListener').mockImplementation((...given: Parameters<typeof add>) => { listening.add(given[0]); add.apply(window, given) })
  vi.spyOn(window, 'removeEventListener').mockImplementation((...given: Parameters<typeof remove>) => { listening.delete(given[0]); remove.apply(window, given) })
  const keeper = open()
  expect([...listening]).toEqual(['beforeunload', 'pagehide'])
  keeper.leave()
  await later(100)
  expect([...listening]).toEqual([]) // with one the browser keeps no page to come back to
})

it('what is typed on while the two wait for a choice is kept beside the other as well', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  expect(keeper.state).toMatchObject({ latest: 4, draft: false }) // so the page lists them
  type(keeper, ' and')
  await later(10_000)
  type(keeper, ' more')
  await later(6000)
  expect([server.text, server.versions.slice(-2)]).toEqual(['theirs', ['one mine and more', 'theirs']])
  expect(keeper.state).toMatchObject({ phase: 'apart', apart: { mine: 5, theirs: 6 }, latest: 6 })
  await later(60_000)
  expect(server.of('/aside').length).toBe(2) // nothing more was typed
  server.fail = 'down'
  type(keeper, '!')
  await later(20_000)
  expect(closing().asks).toBe(true)
  server.fail = null
  await later(20_000)
  expect(server.versions.slice(-2)).toEqual(['one mine and more!', 'theirs'])
  expect(closing()).toEqual({ asks: false, left: [] })
  await keeper.takeTheirs()
  expect([text, server.versions.at(-1)]).toEqual(['theirs', 'theirs'])
})

it('while they wait, what was typed and taken back makes no version, and a choice ends the asking', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  type(keeper, '!')
  text = 'one mine'
  keeper.typed()
  await later(30_000)
  expect(server.of('/aside').length).toBe(1)
  server.fail = 'down'
  type(keeper, '?')
  await later(16_000)
  server.fail = null
  await keeper.takeMine()
  type(keeper, '!')
  expect(closing().asks).toBe(false)
})

it.each([
  ['a version is asked for', (keeper: Keeper) => keeper.keepVersion('v')],
  ['the document is to be moved to the trash', (keeper: Keeper) => keeper.flush()],
])('what is typed on while they wait is kept also when %s', async (_, act) => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  type(keeper, ' and on')
  await expect(act(keeper)).rejects.toMatchObject({ code: 'WRITTEN_ELSEWHERE' })
  expect(server.versions, 'both texts are versions, as the refusal says').toContain('one mine and on')
  type(keeper, ' and more')
  keeper.leave()
  await later(2000)
  expect([server.text, server.versions.at(-2)]).toEqual(['theirs', 'one mine and on and more'])
})

it('what is typed as a request that fails is on its way is sent after it', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  type(keeper, ' and')
  server.before.push(async () => { type(keeper, ' on'); return server.refuse(503, 'CATALOG_BUSY') })
  await expect(keeper.flush()).rejects.toMatchObject({ code: 'CATALOG_BUSY' })
  await later(16_000)
  expect(server.versions.at(-2)).toBe('one mine and on')
  await keeper.takeTheirs()
})

it('says why what is typed on is not kept beside the other, and asks again only what may pass', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  server.fail = { status: 400, code: 'TEXT_TOO_LARGE' }
  type(keeper, ' and far too much')
  await later(600_000)
  expect(server.of('/aside').length).toBe(2)
  expect(keeper.state).toMatchObject({ phase: 'apart', stuck: true, failure: { code: 'TEXT_TOO_LARGE' } })
  expect(closing().asks).toBe(true)
  server.fail = { status: 503, code: 'CATALOG_BUSY' }
  type(keeper, '.')
  await later(40_000)
  expect(server.of('/aside').length).toBeGreaterThan(3)
  expect(keeper.state).toMatchObject({ stuck: false, failure: { code: 'CATALOG_BUSY' } })
  server.fail = null
  await later(16_000)
  expect(keeper.state).toMatchObject({ phase: 'apart', failure: null })
  expect(server.versions.at(-2)).toBe('one mine and far too much.')
  server.fail = { status: 409, code: 'DOCUMENT_TRASHED' } // each try is a run that failed
  type(keeper, '!')
  await later(600_000)
  expect(keeper.state.failure?.code).toBe('DOCUMENT_TRASHED')
  expect(server.of('/aside').filter(({ body }) => body.text?.endsWith('!')).length).toBe(1)
  server.fail = null
  await keeper.again() // it was restored
  expect([keeper.state.failure, server.versions.at(-2)]).toEqual([null, 'one mine and far too much.!'])
  await keeper.takeTheirs()
})

it('two that come to the same text are not apart', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.elsewhere('one two')
  await later(3000)
  expect(keeper.state).toMatchObject({ phase: 'kept', apart: null })
  type(keeper, ' three')
  await later(3000)
  expect(server.text).toBe('one two three')
})

it('a text that is the one it was made from is no other, whoever wrote it again', async () => {
  const keeper = open()
  type(keeper, ' two')
  Object.assign(server, { edit: 7, writer: 'other', number: 1 }) // there and back
  await later(3000)
  expect([server.text, keeper.state.phase, server.versions]).toEqual(['one two', 'kept', ['one']])
})

it('two pages on one document: neither takes the place of the other’s text', async () => {
  const a = keepText({ level: 'acme', document: server.shown(), versionAfter: () => 60 })
  const b = keepText({ level: 'acme', document: server.shown(), versionAfter: () => 60 })
  const texts = { a: 'one', b: 'one' }
  a.attach({ text: () => texts.a, show: (other) => { texts.a = other } })
  b.attach({ text: () => texts.b, show: (other) => { texts.b = other } })
  texts.a += ' of a'
  a.typed()
  await later(500)
  texts.b += ' of b'
  b.typed()
  await later(5000)
  expect([texts.a, texts.b, server.text]).toEqual(['one of a', 'one of b', 'one of a'])
  expect([a.state.phase, b.state.phase]).toEqual(['kept', 'apart'])
  // a goes on: its text came back as it was, so nothing stands in its way
  texts.a += ' and on'
  a.typed()
  await later(5000)
  expect([a.state.phase, server.text]).toEqual(['kept', 'one of a and on'])
  await b.takeMine()
  expect(server.versions).toEqual(expect.arrayContaining(['one of a and on', 'one of b']))
  expect(a.seen(server.shown())).toBe(true)
  expect([texts.a, texts.b]).toEqual(['one of b', 'one of b'])
})

it('a refusal is said, the text stays, and it is sent again', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.fail = { status: 409, code: 'DOCUMENT_TRASHED' }
  await later(3000)
  expect(keeper.state).toMatchObject({ phase: 'failing', failure: { code: 'DOCUMENT_TRASHED', hint: 'Do this.' } })
  server.fail = null
  await keeper.again()
  expect([server.text, keeper.state.phase]).toEqual(['one two', 'kept'])
})

it('one that the same text would get again is not asked for again until it is another', async () => {
  const keeper = open()
  type(keeper, ' too long')
  server.fail = { status: 400, code: 'TEXT_TOO_LARGE' }
  await later(100_000)
  expect(server.of('/draft').length).toBe(1)
  expect(keeper.state.stuck).toBe(true)
  server.fail = null
  text = 'short'
  keeper.typed()
  expect(keeper.state.stuck).toBe(false)
  await later(3000)
  expect(server.text).toBe('short')
})

it('a named version holds what was typed until then, and fails with a word', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.before.push(async () => { type(keeper, ' three'); return undefined }) // while it is on its way
  const saved = keeper.keepVersion('first')
  expect(await saved).toMatchObject({ version: 2, name: 'first' })
  expect(server.versions).toEqual(['one', 'one two'])
  await later(3000)
  expect(server.text).toBe('one two three')
  server.fail = 'down'
  await expect(keeper.keepVersion('second')).rejects.toMatchObject({ code: 'CONSOLE_STOPPED' })
  server.fail = null
  server.elsewhere('theirs')
  type(keeper, ' four')
  await expect(keeper.keepVersion('third')).rejects.toMatchObject({ code: 'WRITTEN_ELSEWHERE' })
  expect(keeper.state.phase).toBe('apart')
  expect(server.versions).toContain('one two three four')
  await keeper.takeTheirs()
})

it('a version that can’t be kept is said, and the draft is still there', async () => {
  const keeper = open()
  type(keeper, ' two')
  await later(3000)
  server.before.push(async () => server.refuse(500, 'DISK_FULL'))
  await later(60_000)
  expect(keeper.state).toMatchObject({ phase: 'kept', failure: { code: 'DISK_FULL' } })
  await later(120_000)
  expect(server.of('/save').length).toBe(1) // each try would be a failed run
  type(keeper, ' three')
  await later(70_000)
  expect([server.versions, keeper.state.failure]).toEqual([['one', 'one two three'], null])
})

it('one found to be apart after its page was left says so', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  keeper.leave()
  await later(100)
  expect(notice.value).toMatchObject({ failed: true, text: expect.stringContaining('“Plan”') })
  expect(notice.value?.text).toContain('version 3')
  expect([server.text, server.versions.includes('one mine')]).toEqual(['theirs', true])
})

it('and is tried until its text is kept beside the other one', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  type(keeper, ' more')
  server.fail = 'down'
  keeper.leave()
  await later(20_000)
  expect(server.of('/aside').length).toBeLessThan(8)
  expect([keepers.size, failing.size]).toEqual([1, 1])
  server.fail = null
  await later(16_000)
  expect(server.versions).toContain('one mine more')
  expect([server.text, keepers.size, failing.size]).toEqual(['theirs', 0, 0])
})

it('a text that nobody can take can be let go', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.fail = { status: 404, code: 'DOCUMENT_NOT_FOUND' }
  keeper.leave()
  await later(5000)
  expect([keepers.size, failing.size]).toEqual([1, 1])
  keeper.drop()
  expect([keepers.size, failing.size]).toEqual([0, 0])
})

it('goes on as a new document, with what is typed while that one is made', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.fail = { status: 409, code: 'DOCUMENT_TRASHED' }
  await later(3000)
  server.fail = null
  server.before.push(async () => { type(keeper, ' three'); return undefined })
  expect(await keeper.keepAsNew('Plan (kept)', 'note')).toBe('NEW')
  expect(keeper.seen({ ...server.shown(), edit: 9, text: 'of the old one' })).toBe(false)
  type(keeper, ' four')
  keeper.leave()
  expect([findKeeper('acme', 'D'), findKeeper('acme', 'NEW')]).toEqual([undefined, keeper])
  await later(100)
  expect([server.made[0], server.made.at(-1), server.text]).toEqual(['one two', 'one two three four', 'one'])
})

it('and stays where it is when no new one can be made', async () => {
  const keeper = open()
  type(keeper, ' two')
  server.fail = { status: 409, code: 'ARTIFACT_EXISTS' }
  await expect(keeper.keepAsNew('Plan (kept)', 'note')).rejects.toMatchObject({ code: 'ARTIFACT_EXISTS' })
  server.fail = null
  await later(3000)
  expect([server.text, server.made]).toEqual(['one two', []])
})

// -- a piece of a text -----------------------------------------------------------------------------

it('counts a text as the server does', () => {
  // python: zlib.crc32('…'.encode('utf-16-le'))
  expect(['', 'a', 'Grün 🙂\r\n'].map(sumOf)).toEqual([0, 1027557401, 1402799097])
})

it('a piece makes the text of the one it was made from, and cuts no letter in two', () => {
  const texts = ['', 'a', 'ab', 'aXb', 'aa', 'aaa', '🙂', '🙃', '🙂🙂', 'x🙂y', 'x🙃y', '\ud83d\ude42\ud83e\ude42', '\ud83d\ude42']
  for (const old of texts) {
    for (const text of texts) {
      const { from, to, insert } = pieceOf(old, text)
      expect(old.slice(0, from) + insert + old.slice(to), `${old} to ${text}`).toBe(text)
      for (const part of [old.slice(0, from), insert, old.slice(to)]) expect(() => encodeURIComponent(part)).not.toThrow()
    }
  }
})

// -- a page that closes ----------------------------------------------------------------------------

const closing = () => {
  const event = new Event('beforeunload', { cancelable: true })
  const kept = server.of('/left').length
  leaveAll(event)
  leaveAll(new Event('pagehide'))
  return { asks: event.defaultPrevented, left: server.of('/left').slice(kept) }
}

it('a page that closes sends what it has by a request that outlives it', async () => {
  const keeper = open()
  type(keeper, ' two')
  const { asks, left: [left] } = closing()
  expect(asks).toBe(false)
  expect(left?.init.keepalive).toBe(true)
  expect(left?.body).toMatchObject({ text: 'one two', base: 1 })
  await later(0)
  expect(server.versions).toEqual(['one', 'one two'])
})

it('one the browser ends without `pagehide` sent what it had before', async () => {
  const keeper = open()
  type(keeper, ' two')
  leaveAll(new Event('beforeunload', { cancelable: true })) // Edge says no more, now and then
  await later(0)
  expect([server.of('/left')[0]?.init.keepalive, server.versions]).toEqual([true, ['one', 'one two']])
})

it('a letter typed as the page closes is sent too', async () => {
  const keeper = open()
  type(keeper, ' two')
  leaveAll(new Event('beforeunload', { cancelable: true }))
  type(keeper, '!')
  leaveAll(new Event('pagehide'))
  await later(0)
  expect([server.of('/left').length, server.text]).toEqual([2, 'one two!'])
})

it('a page that was about to close, and stays, goes on', async () => {
  const keeper = open()
  type(keeper, ' two')
  leaveAll(new Event('beforeunload', { cancelable: true }))
  await later(3000)
  expect([server.text, keeper.state.phase]).toEqual(['one two', 'kept'])
  type(keeper, ' three')
  leaveAll(new Event('pagehide')) // as a killed tab: no `beforeunload` before it
  await later(0)
  expect(server.versions.at(-1)).toBe('one two three')
})

it('a draft becomes a version, and what is kept already asks nothing', async () => {
  const keeper = open()
  expect(closing()).toEqual({ asks: false, left: [] })
  type(keeper, ' two')
  await later(3000)
  const { asks, left: [left] } = closing()
  expect([asks, left?.body.text, left?.body.pieces]).toEqual([false, undefined, undefined])
  await later(0)
  expect(server.versions).toEqual(['one', 'one two'])
})

it('of a long text only what changed is sent, from each text the server may have', async () => {
  server.text = server.versions[0] = `🙂${'a long line of it\n'.repeat(20_000)}`
  const keeper = open()
  type(keeper, 'a')
  server.before.push(neverAnswers) // a draft on its way: it may come, or not
  await later(2100)
  type(keeper, 'b🙂')
  const { asks, left: [left] } = closing()
  expect(asks).toBe(false)
  const pieces = left?.body.pieces
  const { length } = server.text
  expect(pieces?.map(({ from, to, insert, ...one }) => [one.length, from, to, insert])).toEqual([
    [length, length, length, 'ab🙂'], [length + 1, length + 1, length + 1, 'b🙂'],
  ])
})

it('the page asks to stay when what is typed would not come through', async () => {
  const keeper = open()
  type(keeper, 'x'.repeat(100_000)) // too much for a request that outlives its page
  expect(closing().asks).toBe(true)
  await later(100) // it is sent meanwhile
  expect(server.text.length).toBe(100_003)
  expect(closing().asks).toBe(false)
  server.fail = 'down'
  type(keeper, ' more')
  await later(3000)
  expect(closing().asks).toBe(true)
})

it('a page that is hidden sends at once what it has', async () => {
  const keeper = open()
  type(keeper, ' two')
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
  document.dispatchEvent(new Event('visibilitychange'))
  await later(0)
  expect(server.text).toBe('one two')
  expect(server.of('/save')).toEqual([])
})

it('one that comes back from the browser’s memory goes on where it was', async () => {
  const keeper = open()
  type(keeper, ' two')
  closing()
  await later(0)
  type(keeper, ' three')
  await later(3000)
  expect([server.text, keeper.state.phase]).toEqual(['one two three', 'kept'])
})

it('one that is apart leaves its text beside the other', async () => {
  const keeper = open()
  type(keeper, ' mine')
  server.elsewhere('theirs')
  await later(3000)
  expect(closing()).toEqual({ asks: false, left: [] }) // it is a version already
  type(keeper, ' more')
  const { left: [left] } = closing()
  expect(left?.body).toMatchObject({ text: 'one mine more', base: 1 }) // which the document has no more
  await keeper.takeTheirs()
})
