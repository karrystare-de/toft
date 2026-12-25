// What keeps the SQL that is typed for a query while it is not saved (`queries/keeper.ts`): a draft
// is told as kept only once the server has it, and never takes the place of another unseen.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { failing } from '../src/poll'
import { type Edit, editOf, forgetKeepers, type Keeper, newOf } from '../src/screens/queries/keeper'
import type { Drafted, Typed } from '../src/screens/queries/shapes'
import { leaveAll } from '../src/sending'

const AT = '/api/levels/acme/queries/Q/'
interface Body { sql?: string; after?: number; rev?: number; base?: number; writer?: string; number?: number; discard?: boolean }

/** The draft of one query, by the server's own rules (plugins/query/src/toft_query/drafts.py). */
class Server {
  saved = 'one'
  text: Edit | null = null
  edit = 0
  writer: string | undefined
  number = 0
  asked: { path: string; body: Body; keepalive: boolean }[] = []
  /** What it says instead of an answer, or is waited for before it. */
  fail: string | null = null
  before: (() => Promise<void> | void) | null = null
  /** Whether the answer to what it did is lost. */
  lost = false

  typed = (): Typed => ({
    of: 'Q', name: 'orders', status: 'active', engine: 'sqlite', after: this.text?.after ?? null, rev: this.text?.rev ?? null,
    bytes: this.text?.sql.length ?? null, typed_at: this.text && '2026-12-22T14:00:00Z', description: null, sql: this.text?.sql ?? null, edit: this.edit, run: null,
  })
  put(text: Edit | null, { writer, number }: Body = {}) {
    if (JSON.stringify(text) !== JSON.stringify(this.text)) this.edit += 1
    Object.assign(this, { text, writer, number })
  }
  /** Another page's, made from what there is. */
  other(sql: string | null) { this.put(sql === null ? null : { sql, after: 1, rev: 1 }, { writer: 'other', number: 1 }) }
  #refuse = (code: string) => new Response(JSON.stringify({ error: { code, message: 'no', hint: 'how' } }), { status: 409 })

  fetch = async (address: string, init: RequestInit = {}): Promise<Response> => {
    const path = address.replace(AT, '')
    const body = JSON.parse(String(init.body ?? '{}')) as Body
    this.asked.push({ path, body, keepalive: !!init.keepalive })
    const stop = new Promise<never>((_, reject) => { init.signal?.addEventListener('abort', () => reject(new DOMException('', 'AbortError'))) })
    stop.catch(() => {})
    if (this.before) await Promise.race([this.before(), stop])
    if (this.fail === 'down') throw new TypeError('no connection')
    if (this.fail) return this.#refuse(this.fail)
    const said = this.#does(path, body)
    if (this.lost) throw new TypeError('no connection')
    return said instanceof Response ? said : new Response(JSON.stringify(said))
  }
  #does(path: string, body: Body): object {
    if (path === 'typed') return { typed: this.typed(), warnings: [] }
    const isLate = body.writer === this.writer && (body.number ?? 0) <= this.number
    const follows = body.writer === this.writer && !isLate
    const text = body.discard || body.sql === this.saved ? null : { sql: body.sql ?? '', after: body.after ?? 0, rev: body.rev ?? 0 }
    if (isLate) return { kept: false, draft: !!this.text, edit: this.edit, typed_at: null }
    if (this.text && !follows && body.base !== this.edit && text?.sql !== this.text.sql) return this.#refuse('DRAFT_STALE')
    const secret = (text?.sql ?? '').split('\n').flatMap((line, i) => (line.includes('password') ? [i + 1] : []))
    if (text) text.sql = text.sql.split('\n').filter((_, i) => !secret.includes(i + 1)).join('\n')
    if (secret.length && !text?.sql) return this.#refuse('SECRET_IN_TEXT')
    const kept = text?.sql === this.saved ? null : text
    this.put(kept, body)
    return {
      of: 'Q', kept: true, draft: !!kept, edit: this.edit, typed_at: kept && '2026-12-22T15:00:00Z', left_out: secret.length ? { lines: secret, texts: [] } : null,
      warnings: secret.length ? [{ code: 'SECRET_IN_TEXT', message: `line ${secret.join()} holds a password`, hint: 'Take it out.' }] : [],
    } satisfies Drafted & { warnings: unknown }
  }
  of = (path: string) => this.asked.filter((one) => one.path === path)
}

let server: Server
const later = (ms: number) => vi.advanceTimersByTimeAsync(ms)
beforeEach(() => {
  vi.useFakeTimers({ now: new Date('2026-12-22T15:00:00Z') })
  server = new Server()
  vi.stubGlobal('fetch', server.fetch)
})
afterEach(() => {
  forgetKeepers()
  expect(failing.size).toBe(0)
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const begin = (): Keeper<Edit> => {
  const keeper = editOf('acme', 'Q')
  keeper.shows('orders')
  keeper.seen(server.typed())
  return keeper
}
const type = (keeper: Keeper<Edit>, sql: string, isSaved = false) => keeper.typed({ sql, after: 1, rev: 1 }, isSaved)
const sqlOf = (keeper: Keeper<Edit>) => keeper.state.text?.sql
const refusal = async (work: Promise<unknown>) => work.then(() => null, (error: { code: string }) => error.code)

it('what is typed is sent two seconds after the last letter, and every 15 s while it goes on', async () => {
  const keeper = begin()
  type(keeper, 'a')
  await later(1500)
  type(keeper, 'ab')
  await later(1900)
  expect([server.asked, keeper.state.phase]).toEqual([[], 'typing'])
  await later(100)
  expect(server.asked.map(({ path, body }) => [path, body.sql, body.base, body.number])).toEqual([['draft', 'ab', 0, 1]])
  expect([keeper.state.phase, keeper.state.keptAt]).toEqual(['kept', '2026-12-22T15:00:00Z'])
  for (let i = 0; i < 40; i += 1) {
    type(keeper, `ab${i}`)
    await later(500)
  }
  expect(server.of('draft')).toHaveLength(2)
  await later(2000)
  expect(server.of('draft').map(({ body }) => [body.base, body.number])).toEqual([[0, 1], [1, 2], [2, 3]])
  expect(new Set(server.asked.map(({ body }) => body.writer)).size).toBe(1)
  expect(server.text).toEqual({ sql: 'ab39', after: 1, rev: 1 })
  await later(60_000)
  expect(server.of('draft')).toHaveLength(3)
})
it('it is told as kept only once the answer is there', async () => {
  const keeper = begin()
  let answer = () => {}
  server.before = () => new Promise((done) => { answer = done })
  type(keeper, 'a')
  await later(2000)
  expect([keeper.state.phase, keeper.state.keptAt]).toEqual(['sending', null])
  type(keeper, 'ab') // while the first is on its way
  answer()
  await later(0)
  expect([keeper.state.phase, server.text?.sql]).toEqual(['typing', 'a'])
  server.before = null
  await later(2000)
  expect([keeper.state.phase, server.text?.sql]).toEqual(['kept', 'ab'])
})
it('what is typed back to the saved text is no draft any more', async () => {
  const keeper = begin()
  type(keeper, 'a')
  await later(2000)
  type(keeper, 'one', true)
  expect(sqlOf(keeper)).toBeUndefined()
  await later(2000)
  expect([server.text, keeper.state.phase]).toEqual([null, 'kept'])
})
it('a page that is opened again has the draft there is, and goes on from it', async () => {
  server.other('typed before')
  const keeper = begin()
  expect([sqlOf(keeper), keeper.state.keptAt, keeper.state.phase]).toEqual(['typed before', '2026-12-22T14:00:00Z', 'kept'])
  type(keeper, 'typed before, and now')
  await later(2000)
  expect(server.of('draft')[0]?.body.base).toBe(1)
  expect(server.text?.sql).toBe('typed before, and now')
})

describe('one that fails', () => {
  it('is sent again until it is kept, and says why until then', async () => {
    const keeper = begin()
    server.fail = 'down'
    type(keeper, 'a')
    await later(2000)
    expect([keeper.state.phase, keeper.state.failure?.code, keeper.state.stuck]).toEqual(['failing', 'CONSOLE_STOPPED', false])
    await later(1000)
    expect(server.asked).toHaveLength(2)
    server.fail = null
    await later(2000)
    expect([keeper.state.phase, keeper.state.failure, server.text?.sql]).toEqual(['kept', null, 'a'])
  })
  it('is sent as soon as the page is seen again, but not what would be refused again', async () => {
    const keeper = begin()
    server.fail = 'down'
    type(keeper, 'a')
    await later(60_000)
    server.fail = null
    document.dispatchEvent(new Event('visibilitychange'))
    await later(0)
    expect(server.text?.sql).toBe('a')
    type(keeper, 'password')
    await later(2000)
    const asked = server.asked.length
    document.dispatchEvent(new Event('visibilitychange'))
    await later(0)
    expect([keeper.state.stuck, server.asked.length]).toEqual([true, asked])
  })
  it('is sent no more when it would be refused again, until it is another text', async () => {
    const keeper = begin()
    type(keeper, 'password')
    await later(2000)
    expect([keeper.state.phase, keeper.state.failure?.code, keeper.state.stuck]).toEqual(['failing', 'SECRET_IN_TEXT', true])
    await later(120_000)
    expect(server.asked).toHaveLength(1)
    type(keeper, 'a password')
    expect(keeper.state.failure?.code, 'it is not kept yet, and says so all the while').toBe('SECRET_IN_TEXT')
    await later(1900)
    expect(server.asked).toHaveLength(1)
    await later(100)
    expect(server.asked).toHaveLength(2)
    type(keeper, 'a')
    await later(2000)
    expect([keeper.state.phase, keeper.state.failure, server.text?.sql]).toEqual(['kept', null, 'a'])
  })
  it('is kept but for the line that holds a password, and is not told as kept', async () => {
    const keeper = begin()
    type(keeper, 'a\npassword\nb')
    await later(2000)
    expect(server.text?.sql).toBe('a\nb')
    expect([keeper.state.phase, keeper.state.isPartly, keeper.state.stuck, sqlOf(keeper)]).toEqual(['failing', true, true, 'a\npassword\nb'])
    expect([keeper.state.failure?.message, keeper.state.keptAt]).toEqual(['line 2 holds a password', '2026-12-22T15:00:00Z'])
    await later(120_000)
    expect(server.asked).toHaveLength(1)
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    await later(0) // while the browser asks, it is tried once more
    expect(server.asked).toHaveLength(2)
    // what the server has is this page's own text, and no other one that came from elsewhere
    keeper.seen(server.typed())
    server.lost = true
    type(keeper, 'a\npassword\nbc')
    await later(2000)
    expect([server.text?.sql, keeper.state.isPartly, keeper.state.failure?.code]).toEqual(['a\nbc', false, 'CONSOLE_STOPPED'])
    server.lost = false
    type(keeper, 'a\nbc')
    await later(2000)
    expect([server.text?.sql, keeper.state.phase, keeper.state.isPartly, keeper.state.failure]).toEqual(['a\nbc', 'kept', false, null])
  })
  it('the rest is what a text typed elsewhere is told apart from, and what a discard throws away', async () => {
    const keeper = begin()
    type(keeper, 'a\npassword')
    await later(2000)
    server.writer = 'restored' // the draft is the same, and not known as this page's any more
    server.edit += 1
    type(keeper, 'a\nb')
    await later(2000)
    expect([server.text?.sql, keeper.state.phase]).toEqual(['a\nb', 'kept'])
    type(keeper, 'a\nb\npassword')
    await later(2000)
    await keeper.discard()
    expect([server.text, sqlOf(keeper), keeper.state.isPartly]).toEqual([null, undefined, false])
  })
  it('one that is what is saved but for the line with the password leaves no draft', async () => {
    const keeper = begin()
    type(keeper, 'one\npassword')
    await later(2000)
    expect([server.text, keeper.state.phase, keeper.state.keptAt]).toEqual([null, 'failing', null])
  })
  it('a page that was left says of which query some of the text is not kept', async () => {
    const keeper = begin()
    type(keeper, 'a\npassword')
    keeper.leave()
    await later(0)
    expect([...failing.values()].map(({ failure }) => failure.message)).toEqual(['not all you typed for orders is kept: line 2 holds a password'])
    keeper.shows('orders')
  })
  it('is sent again after a refusal that has nothing to do with the text', async () => {
    const keeper = begin()
    server.fail = 'TENANT_ARCHIVED'
    type(keeper, 'a')
    await later(2000)
    expect([keeper.state.phase, keeper.state.failure?.code, keeper.state.stuck]).toEqual(['failing', 'TENANT_ARCHIVED', false])
    server.fail = null // it was unarchived in a terminal, and nobody told the page
    await later(1000)
    expect([keeper.state.phase, server.text?.sql]).toEqual(['kept', 'a'])
  })
  it('says so when no answer comes, and is tried again', async () => {
    const keeper = begin()
    server.before = () => new Promise(() => {})
    type(keeper, 'a')
    await later(12_000)
    expect([keeper.state.phase, keeper.state.failure?.code]).toEqual(['failing', 'NOT_ANSWERED'])
    server.before = null
    await later(52_000)
    expect([keeper.state.phase, server.text?.sql]).toEqual(['kept', 'a'])
  })
  it('whose answer alone was lost is no other text', async () => {
    const keeper = begin()
    server.lost = true
    type(keeper, 'a')
    await later(2000)
    server.lost = false
    await later(1000)
    expect([keeper.state.phase, keeper.state.other, server.text?.sql]).toEqual(['kept', null, 'a'])
  })
})

describe('two that type at once', () => {
  const two = async () => {
    const keeper = begin()
    server.other('theirs')
    type(keeper, 'mine')
    await later(2000)
    return keeper
  }
  it('are both kept until one is chosen, and nothing is written over', async () => {
    const keeper = await two()
    expect([keeper.state.phase, keeper.state.other?.text.sql, sqlOf(keeper), server.text?.sql]).toEqual(['apart', 'theirs', 'mine', 'theirs'])
    type(keeper, 'mine, and more')
    await later(60_000)
    expect([server.of('draft').length, server.text?.sql]).toEqual([1, 'theirs'])
  })
  it('go on with mine, and the other text is given back for its Undo', async () => {
    const keeper = await two()
    expect((await keeper.takeMine())?.sql).toBe('theirs')
    expect([keeper.state.phase, keeper.state.other, server.text?.sql]).toEqual(['kept', null, 'mine'])
    await keeper.back({ sql: 'theirs', after: 1, rev: 1 }, { sql: 'mine', after: 1, rev: 1 })
    expect([sqlOf(keeper), server.text?.sql]).toEqual(['theirs', 'theirs'])
  })
  it('go on with the other, and mine is given back for its Undo', async () => {
    const keeper = await two()
    expect((await keeper.takeOther())?.sql).toBe('mine')
    expect([keeper.state.phase, sqlOf(keeper), server.text?.sql]).toEqual(['kept', 'theirs', 'theirs'])
    await keeper.back({ sql: 'mine', after: 1, rev: 1 }, { sql: 'theirs', after: 1, rev: 1 })
    expect(server.text?.sql).toBe('mine')
  })
  it('a change of the other shows, and mine goes on once the other is gone', async () => {
    const keeper = await two()
    server.put({ sql: 'theirs, and more', after: 1, rev: 1 }, { writer: 'other', number: 2 })
    keeper.seen(server.typed())
    expect(keeper.state.other?.text.sql).toBe('theirs, and more')
    server.put(null, { writer: 'other', number: 3 }) // saved there, or thrown away
    keeper.seen(server.typed())
    await later(2000)
    expect([keeper.state.other, keeper.state.phase, server.text?.sql]).toEqual([null, 'kept', 'mine'])
  })
  it('an older text of the other, that a slow answer brings, takes no newer one’s place', async () => {
    const keeper = await two()
    const slow = server.typed()
    server.put({ sql: 'theirs, and more', after: 1, rev: 1 }, { writer: 'other', number: 2 })
    keeper.seen(server.typed())
    keeper.seen(slow)
    expect(keeper.state.other?.text.sql).toBe('theirs, and more')
  })
  it('nothing is asked once the other says what mine does', async () => {
    const keeper = await two()
    server.put({ sql: 'mine', after: 1, rev: 1 }, { writer: 'other', number: 2 })
    keeper.seen(server.typed())
    expect(keeper.state.other).toBeNull()
    await later(2000)
    expect([keeper.state.phase, sqlOf(keeper), server.text?.sql]).toEqual(['kept', 'mine', 'mine'])
  })
  it('mine is told at once to be made from the other, so it is sent a single time', async () => {
    const keeper = await two()
    const before = server.asked.length
    await keeper.takeMine()
    expect(server.asked.slice(before).map(({ path, body }) => [path, body.base])).toEqual([['draft', 1]])
  })
  it('one that is chosen as the other goes on is asked about again', async () => {
    const keeper = await two()
    server.put({ sql: 'theirs, and more', after: 1, rev: 1 }, { writer: 'other', number: 2 })
    expect(await refusal(keeper.takeMine())).toBe('TYPED_ELSEWHERE')
    expect([keeper.state.other?.text.sql, server.text?.sql]).toEqual(['theirs, and more', 'theirs, and more'])
  })
  it('one who typed all back to what is saved has the other text, as there is nothing to choose', async () => {
    const keeper = begin()
    type(keeper, 'mine')
    await later(2000)
    server.other('theirs')
    type(keeper, 'one', true)
    await later(2000)
    expect([sqlOf(keeper), server.text?.sql, keeper.state.phase, keeper.state.other]).toEqual(['theirs', 'theirs', 'kept', null])
  })
  it('typing all back to what is saved drops a draft that was only written again elsewhere', async () => {
    const keeper = begin()
    type(keeper, 'mine')
    await later(2000)
    server.other('theirs')
    server.other('mine')
    type(keeper, 'one', true)
    await later(2000)
    expect([sqlOf(keeper), server.text, keeper.state.phase]).toEqual([undefined, null, 'kept'])
  })
  it('of the same words is one', async () => {
    const keeper = begin()
    server.other('mine')
    type(keeper, 'mine')
    await later(2000)
    expect([keeper.state.phase, keeper.state.other]).toEqual(['kept', null])
  })
  it('a newer text from elsewhere shows when nothing here waits, and the one it took the place of is said', async () => {
    const keeper = begin()
    type(keeper, 'mine')
    expect(keeper.seen({ ...server.typed(), edit: 9, sql: 'theirs', after: 1, rev: 1 })).toBeUndefined() // mine waits
    await later(2000)
    expect(sqlOf(keeper)).toBe('mine')
    server.other('mine, and theirs')
    expect(keeper.seen(server.typed())?.sql).toBe('mine')
    expect([sqlOf(keeper), keeper.state.phase]).toEqual(['mine, and theirs', 'kept'])
    expect(keeper.seen({ ...server.typed(), edit: 1, sql: 'mine' }), 'an answer that comes late').toBeUndefined()
    expect(sqlOf(keeper)).toBe('mine, and theirs')
    server.other(null)
    expect(keeper.seen(server.typed())?.sql).toBe('mine, and theirs')
    expect(sqlOf(keeper)).toBeUndefined()
  })
})

describe('a save', () => {
  const saved = (server: Server, sql: string) => (writing: Body) => {
    server.asked.push({ path: 'save', body: { ...writing, sql }, keepalive: false })
    server.saved = sql
    server.put(null, writing)
    return Promise.resolve(2)
  }
  it('says which text it is, waits for no draft on its way, and leaves none', async () => {
    const keeper = begin()
    server.before = () => new Promise(() => {})
    type(keeper, 'a')
    await later(2000)
    server.before = null
    const seen: unknown[] = []
    expect(await keeper.saving(saved(server, 'a'), (rev, since) => { seen.push(rev, since); return null })).toBe(2)
    const [draft, save] = server.asked
    expect(save?.body).toEqual({ sql: 'a', base: 0, writer: draft?.body.writer, number: 3 })
    expect(seen).toEqual([2, null])
    expect([sqlOf(keeper), keeper.state.phase, keeper.state.failure]).toEqual([undefined, 'kept', null])
    await later(60_000)
    expect(server.asked).toHaveLength(2)
  })
  it('a draft that it stops is told as no failure, and a poll meanwhile takes no text away', async () => {
    const keeper = begin()
    type(keeper, 'a')
    await later(2000)
    server.before = () => new Promise(() => {})
    type(keeper, 'ab')
    await later(2000)
    server.before = null
    await keeper.saving(async (writing) => {
      expect([keeper.state.phase, keeper.state.failure]).toEqual(['typing', null])
      const done = await saved(server, 'ab')(writing) // the server has it, and its answer is on the way
      expect(keeper.seen(server.typed())).toBeUndefined()
      expect(sqlOf(keeper)).toBe('ab')
      return done
    }, () => null)
    expect([sqlOf(keeper), keeper.state.phase]).toEqual([undefined, 'kept'])
  })
  it('a poll while a kept text is saved takes it from no page', async () => {
    const keeper = begin()
    type(keeper, 'a')
    await later(2000)
    await keeper.saving(async (writing) => {
      const done = await saved(server, 'a')(writing)
      expect(keeper.seen(server.typed())).toBeUndefined()
      expect(sqlOf(keeper)).toBe('a')
      return done
    }, () => null)
  })
  it('whose page closes while it is under way leaves no draft of what it saved', async () => {
    const keeper = begin()
    type(keeper, 'a')
    void keeper.saving(async (writing) => {
      server.put(null, writing)
      await new Promise(() => {}) // the page is closed by then
    }, () => null)
    await later(0)
    leaveAll(new Event('beforeunload', { cancelable: true }))
    await later(0)
    expect(server.asked.at(-1)).toMatchObject({ path: 'left', keepalive: true, body: { sql: 'a' } })
    expect(server.text).toBeNull()
  })
  it('what was typed while it was under way is an edit of what was saved', async () => {
    const keeper = begin()
    type(keeper, 'a')
    let answer = () => {}
    const under = keeper.saving(async (writing) => {
      await new Promise<void>((done) => { answer = done })
      return saved(server, 'a')(writing)
    }, (rev, since) => since && { ...since, after: rev, rev })
    await later(0)
    type(keeper, 'ab')
    await later(5000)
    expect(server.of('draft')).toEqual([])
    answer()
    await under
    expect(keeper.state.text).toEqual({ sql: 'ab', after: 2, rev: 2 })
    await later(2000)
    expect(server.text).toEqual({ sql: 'ab', after: 2, rev: 2 })
  })
  it('what was typed while it waited for its turn is not what it saves', async () => {
    const keeper = begin()
    type(keeper, 'a')
    const [first, second] = [vi.fn(), vi.fn()]
    const one = keeper.saving(saved(server, 'a'), (_, since) => { first(since); return since })
    const two = keeper.saving(saved(server, 'a'), (_, since) => { second(since?.sql); return since })
    type(keeper, 'ab')
    await Promise.all([one, two])
    expect([first.mock.calls, second.mock.calls]).toEqual([[[{ sql: 'ab', after: 1, rev: 1 }]], [['ab']]])
    await later(2000)
    expect(server.text?.sql).toBe('ab')
  })
  it('that fails leaves the text to be kept', async () => {
    const keeper = begin()
    type(keeper, 'a')
    expect(await refusal(keeper.saving(() => Promise.reject({ code: 'QUERY_CHANGED' }), () => null))).toBe('QUERY_CHANGED')
    await later(2000)
    expect([sqlOf(keeper), server.text?.sql, keeper.state.phase]).toEqual(['a', 'a', 'kept'])
  })
})

describe('thrown away', () => {
  it('it is gone at the server too, and comes back', async () => {
    const keeper = begin()
    type(keeper, 'a')
    await later(2000)
    const was = await keeper.discard()
    expect([was?.sql, sqlOf(keeper), server.text]).toEqual(['a', undefined, null])
    expect(server.asked.at(-1)?.body).toMatchObject({ discard: true, base: 1, number: 2 })
    await keeper.back(was as Edit, null)
    expect([sqlOf(keeper), server.text?.sql]).toEqual(['a', 'a'])
  })
  it('it is there still when that fails', async () => {
    const keeper = begin()
    type(keeper, 'a')
    await later(2000)
    server.fail = 'LEVEL_BUSY'
    expect(await refusal(keeper.discard())).toBe('LEVEL_BUSY')
    expect(sqlOf(keeper)).toBe('a')
  })
  it('one whose answer was lost is thrown away at the server too', async () => {
    const keeper = begin()
    server.lost = true
    type(keeper, 'a')
    await later(2000)
    expect([server.text?.sql, keeper.state.phase]).toEqual(['a', 'failing']) // it came, and nobody here knows
    server.lost = false
    await keeper.discard()
    expect([server.text, sqlOf(keeper)]).toEqual([null, undefined])
  })
  it('nothing is asked of a server that has none of it', async () => {
    const keeper = begin()
    type(keeper, 'password')
    await later(2000)
    await keeper.discard()
    expect([server.asked.length, sqlOf(keeper), keeper.state.phase, keeper.state.failure]).toEqual([1, undefined, 'kept', null])
  })
  it('another one that was typed meanwhile stays, and shows', async () => {
    const keeper = begin()
    type(keeper, 'a')
    await later(2000)
    server.other('theirs')
    expect((await keeper.discard())?.sql).toBe('a')
    expect([sqlOf(keeper), server.text?.sql]).toEqual(['theirs', 'theirs'])
  })
  it('what is typed meanwhile stays, and is kept', async () => {
    const keeper = begin()
    type(keeper, 'a')
    await later(2000)
    let answer = () => {}
    server.before = () => new Promise<void>((done) => { answer = done })
    const under = keeper.discard()
    await later(0)
    type(keeper, 'typed since')
    server.before = null
    answer()
    expect((await under)?.sql).toBe('a')
    expect(sqlOf(keeper)).toBe('typed since')
    await later(2000)
    expect([server.text?.sql, keeper.state.phase]).toEqual(['typed since', 'kept'])
  })
  it('does not come back over what was typed since', async () => {
    const keeper = begin()
    type(keeper, 'a')
    const was = await keeper.discard()
    type(keeper, 'b')
    expect(await refusal(keeper.back(was as Edit, null))).toBe('EDITED_SINCE')
    expect(sqlOf(keeper)).toBe('b')
  })
})

describe('a page that goes', () => {
  const goes = () => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return event.defaultPrevented }
  it('sends what waits, and the browser asks nothing', () => {
    const keeper = begin()
    expect(goes()).toBe(false)
    type(keeper, 'a')
    expect(goes()).toBe(false)
    leaveAll(new Event('pagehide'))
    expect(server.asked).toEqual([{ path: 'left', body: { sql: 'a', after: 1, rev: 1, base: 0, writer: expect.any(String), number: 1 }, keepalive: true }])
  })
  it('that stays after all sends it again, as a later one', async () => {
    const keeper = begin()
    type(keeper, 'a')
    goes()
    await later(2000)
    expect(server.asked.map(({ path, body }) => [path, body.number])).toEqual([['left', 1], ['draft', 2]])
    expect(keeper.state.phase).toBe('kept')
    expect(goes()).toBe(false)
    expect(server.asked).toHaveLength(2)
  })
  it('has the browser ask about a text that would not come through', async () => {
    const keeper = begin()
    type(keeper, 'x'.repeat(70_000)) // more than outlives a page
    expect([goes(), server.of('left')]).toEqual([true, []])
    await later(0)
    expect([server.text?.sql.length, goes()]).toEqual([70_000, false])
    type(keeper, 'password')
    await later(2000)
    expect([goes(), server.of('left')]).toEqual([true, []])
    type(keeper, 'a')
    await later(2000)
    server.other('theirs')
    type(keeper, 'mine')
    await later(2000)
    expect([keeper.state.phase, goes(), server.of('left')]).toEqual(['apart', true, []])
    await keeper.takeOther()
    expect(goes()).toBe(false)
  })
  it('one that stays open after all throws away what it sent as well', async () => {
    const keeper = begin()
    type(keeper, 'a')
    expect(goes()).toBe(false)
    await later(0)
    expect(server.text?.sql).toBe('a') // nobody told this page that it came
    await keeper.discard()
    expect([server.text, sqlOf(keeper)]).toEqual([null, undefined])
  })
  it('sends no more than outlives a page, all texts together, and has the browser ask about the rest', () => {
    begin()
    type(editOf('acme', 'Q'), 'x'.repeat(40_000))
    const other = newOf('acme')
    other.shows('a new query')
    other.typed({ sql: 'y'.repeat(40_000), name: '', engine: 'sqlite', description: '' })
    expect(goes()).toBe(true)
    expect(server.asked.filter(({ keepalive }) => keepalive).map(({ body }) => body.sql?.[0])).toEqual(['x'])
  })
  it('sends it at once when it is hidden, or its reader goes elsewhere', async () => {
    const keeper = begin()
    type(keeper, 'a')
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    await later(0)
    expect(server.text?.sql).toBe('a')
    type(keeper, 'ab')
    keeper.leave()
    await later(0)
    expect(server.text?.sql).toBe('ab')
  })
  it('leaves word of a text that is not kept, and goes on with it', async () => {
    const keeper = begin()
    server.fail = 'down'
    type(keeper, 'a')
    keeper.leave()
    await later(0)
    expect([...failing.values()].map(({ failure }) => failure.message)).toEqual([expect.stringContaining('what you typed for orders is not kept')])
    keeper.shows('orders') // the page says it itself
    expect(failing.size).toBe(0)
    keeper.leave()
    expect(failing.size).toBe(1)
    server.fail = null
    await later(20_000)
    expect([failing.size, server.text?.sql]).toEqual([0, 'a'])
  })
})

it('the new query has one of its own, with its name, its engine and what it answers', async () => {
  const at = '/api/levels/acme/queries/new/draft'
  const sent: object[] = []
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    sent.push([path, JSON.parse(String(init.body))])
    return new Response(JSON.stringify({ of: 'new', kept: true, draft: true, edit: 1, typed_at: null }))
  })
  const keeper = newOf('acme')
  expect(newOf('acme')).toBe(keeper)
  expect(newOf('borealis')).not.toBe(keeper)
  keeper.typed({ sql: '', name: 'da', engine: 'oracle', description: '' })
  await later(2000)
  expect(sent).toEqual([[at, { sql: '', name: 'da', engine: 'oracle', description: '', base: 0, writer: expect.any(String), number: 1 }]])
})
