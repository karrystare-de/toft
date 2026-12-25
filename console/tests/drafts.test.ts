// What keeps what is typed for a task, an initiative, a description or a note (`drafts.ts`): the
// same keeper as a query's (`querykeeper.test.ts`), with what is its own.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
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
it('its types are the server’s own answers', () => {
  const { none, kept, typed, partly } = answers.drafts
  const keeper = draftOf({ level: 'acme', save: 'work.create' })
  expect(Object.keys(none.typed).sort()).toEqual(['edit', 'of', 'save', 'texts', 'typed_at', 'was'])
  keeper.seen(typed.typed)
  expect(keeper.state.text).toEqual({ texts: { title: 'Call the bank', due: 'fryday' }, was: {} })
  expect([kept.kept, kept.edit, partly.left_out.rest]).toEqual([true, 1, { title: 'Call', description: 'Ask Ana' }])
})
