// What keeps what is typed for a task, an initiative, a description or a note (`drafts.ts`): the
// same keeper as a query's (`querykeeper.test.ts`), with what is its own.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { draftOf, forgetDrafts, type Keeper, type Texts, type Typing } from '../src/drafts'
import { failing } from '../src/poll'
import { leaveAll } from '../src/sending'
import answers from './answers.json'
import { DraftServer } from './typing'

let server: DraftServer
const later = (ms: number) => vi.advanceTimersByTimeAsync(ms)
beforeEach(() => {
  vi.useFakeTimers({ now: new Date('2026-12-22T15:00:00Z') })
  server = new DraftServer()
  vi.stubGlobal('fetch', server.fetch)
})
afterEach(() => {
  forgetDrafts()
  expect(failing.size).toBe(0)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
const begin = (of = 'T'): Keeper => {
  const keeper = draftOf({ level: 'acme', save: 'work.update', of })
  keeper.shows('the description of x')
  return keeper
}
const typing = (description: string): Typing => ({ texts: { description }, was: { description: 'was' } })

it('is on the server two seconds after a letter, while the typing goes on too', async () => {
  const keeper = begin()
  for (let i = 0; i < 20; i += 1) {
    keeper.typed(typing(`text ${i}`))
    await later(250)
  }
  expect(server.asked.map(({ at, path, body }) => [at, path, (body.texts as Texts).description])).toEqual([
    ['work.update:T', 'draft', 'text 7'], ['work.update:T', 'draft', 'text 15'],
  ])
  await later(1000)
  expect([server.texts(), keeper.state.phase]).toEqual([{ description: 'text 19' }, 'kept'])
  expect(server.asked.at(-1)?.body).toMatchObject({ was: { description: 'was' }, number: 3 })
})
it('of what is not there yet has no thing in its place', async () => {
  const keeper = draftOf({ level: 'acme', save: 'work.create' })
  keeper.typed({ texts: { title: 'x' }, was: {} })
  await later(2000)
  expect(server.asked.map(({ at }) => at)).toEqual(['work.create'])
})
it('is each level’s own, also of what is not there yet', async () => {
  const [acme, borealis] = ['acme', 'borealis'].map((level) => draftOf({ level, save: 'work.create' })) as [Keeper, Keeper]
  acme.typed({ texts: { title: 'of acme' }, was: {} })
  expect([borealis.state.text, draftOf({ level: 'acme', save: 'work.create' })]).toEqual([null, acme])
  await later(2000)
  expect([server.asked.length, borealis.state.text]).toEqual([1, null])
})
it('has the rest when a line holds a password, and says so', async () => {
  const keeper = begin()
  keeper.typed(typing('one\npassword=x'))
  await later(2000)
  expect([server.texts(), keeper.state.phase, keeper.state.isPartly]).toEqual([{ description: 'one' }, 'failing', true])
  keeper.typed(typing('one two'))
  await later(2000)
  expect([server.texts(), keeper.state.phase]).toEqual([{ description: 'one two' }, 'kept'])
})
it('is the same whatever order its texts come in, and whatever they were made from', async () => {
  const keeper = begin()
  server.other({ b: '2', a: '1' })
  keeper.typed({ texts: { a: '1', b: '2' }, was: { a: 'x' } })
  await later(2000)
  expect([keeper.state.phase, keeper.state.other]).toEqual(['kept', null])
})
it('of a page that closes goes to what takes a last text', async () => {
  const keeper = begin()
  keeper.typed(typing('last'))
  leaveAll(new Event('beforeunload', { cancelable: true }))
  await later(0)
  expect(server.asked.map(({ path, keepalive }) => [path, keepalive])).toEqual([['left', true]])
  expect(server.texts()).toEqual({ description: 'last' })
})

describe('a save of it that the console ends', () => {
  const closes = () => { leaveAll(new Event('beforeunload', { cancelable: true })) }
  /** One that is started a moment after the last letter. */
  async function started() {
    const keeper = begin()
    keeper.typed(typing('the text'))
    await later(500)
    const save = keeper.saves()
    if (!save) throw new Error('nothing to save')
    return { keeper, save, saved: () => server.saved('work.update', { of: 'T', ...save.draft }) }
  }

  it('has the text, and nothing more of it is sent meanwhile', async () => {
    const { keeper, save } = await started()
    expect([save.text, save.draft]).toMatchObject([typing('the text'), { base: 0, number: 2 }])
    await later(60_000)
    keeper.hurry()
    await keeper.again()
    expect(server.asked).toEqual([])
  })
  it('that ended well leaves no draft and asks for nothing', async () => {
    const { keeper, save, saved } = await started()
    saved()
    void save.over(true)
    expect([keeper.state.text, keeper.state.phase]).toEqual([null, 'kept'])
    await later(5000)
    expect([server.asked, server.texts()]).toEqual([[], null])
  })
  it('takes the text from no page before that hears how it ended', async () => {
    const keeper = begin()
    keeper.typed(typing('the text'))
    await later(2000)
    const save = keeper.saves()
    server.saved('work.update', { of: 'T', ...save?.draft })
    expect(keeper.seen(server.typed('work.update:T'))).toBeUndefined() // no other text took its place
    expect(keeper.state.text).toEqual(typing('the text'))
    void save?.over(true)
    expect(keeper.state.text).toBeNull()
  })
  it.each([['typed back', ['the text, and more', 'the text']], ['typed again', ['', 'the text']]])('that ended well leaves none of the same text that was %s meanwhile', async (_, texts) => {
    const { keeper, save, saved } = await started()
    for (const text of texts) {
      keeper.typed(typing(text), !text)
      await later(3000)
    }
    saved()
    void save.over(true)
    await later(5000)
    expect([keeper.state.text, keeper.state.phase, server.texts()]).toEqual([null, 'kept', null])
  })
  it('of a page that closes before or after it ended leaves none either', async () => {
    for (const order of ['before', 'after']) {
      server.rows.clear()
      forgetDrafts()
      const { saved } = await started()
      if (order === 'after') saved()
      closes()
      await later(0)
      expect(server.asked.at(-1)).toMatchObject({ path: 'left', body: { texts: { description: 'the text' } } })
      if (order === 'before') saved()
      expect([order, server.texts()]).toEqual([order, null])
    }
  })
  it('of a page that closes and failed leaves the text', async () => {
    await started()
    closes()
    await later(0)
    expect(server.texts()).toEqual({ description: 'the text' })
  })
  it('that failed has the text sent at once', async () => {
    const { keeper, save } = await started()
    await later(3000)
    void save.over(false)
    await later(0)
    expect([server.texts(), keeper.state.phase]).toEqual([{ description: 'the text' }, 'kept'])
  })
  it('leaves what is typed meanwhile, also when the page closes', async () => {
    const { keeper, save, saved } = await started()
    keeper.typed(typing('the text, and more'))
    closes()
    await later(0)
    saved()
    expect(server.texts()).toEqual({ description: 'the text, and more' })
    keeper.typed(typing('the text, and more of it'))
    void save.over(true)
    await later(2000)
    expect([server.texts(), keeper.state.phase]).toEqual([{ description: 'the text, and more of it' }, 'kept'])
  })
  it('stops the draft of an earlier letter that is on its way: it brings nothing back', async () => {
    const keeper = begin()
    keeper.typed(typing('the'))
    let answers = () => {}
    vi.stubGlobal('fetch', (address: string, init: RequestInit = {}) => new Promise((ok, no) => {
      answers = () => { ok(server.fetch(address, init)) }
      init.signal?.addEventListener('abort', () => { no(new DOMException('', 'AbortError')) })
    }))
    await later(2000)
    const save = keeper.saves()
    vi.stubGlobal('fetch', server.fetch)
    server.saved('work.update', { of: 'T', ...save?.draft })
    answers() // the console has it only now
    void save?.over(true)
    await later(10_000)
    expect([server.texts(), keeper.state.text]).toEqual([null, null])
  })
  it('of which nobody can say how it ended is asked for, until it is known', async () => {
    const { keeper, save, saved } = await started()
    server.fail = 'down'
    const known = save.over(null)
    await later(20_000)
    expect(keeper.state.phase).toBe('failing') // and says why
    server.fail = null
    saved() // the console ended after that
    await keeper.again()
    await later(20_000)
    expect([await known, keeper.state.text, server.asked]).toEqual([true, null, []])
  })
  it('and is a draft again when it did not end well', async () => {
    const { save } = await started()
    const known = save.over(null)
    await later(100)
    expect([await known, server.texts()]).toEqual([false, { description: 'the text' }])
  })
  it('is none when nothing is typed', () => { expect(begin().saves()).toBeNull() })
})
it('its types are the server’s own answers', () => {
  const { none, kept, typed, partly } = answers.drafts
  const keeper = draftOf({ level: 'acme', save: 'work.create' })
  expect(Object.keys(none.typed).sort()).toEqual(['edit', 'is_saved', 'number', 'of', 'save', 'texts', 'typed_at', 'was', 'writer'])
  keeper.seen(typed.typed)
  expect(keeper.state.text).toEqual({ texts: { title: 'Call the bank', due: 'fryday' }, was: {} })
  expect([kept.kept, kept.edit, partly.left_out.rest]).toEqual([true, 1, { title: 'Call', description: 'Ask Ana' }])
})
