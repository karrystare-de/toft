// Whom a page that stayed open sends anything to, and whose answers it takes, once another program
// may be at the console's address. The proofs are worked out here as the design has them, and as
// tests/unit/console/test_address.py does for the console.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { createApp, defineComponent, ref } from 'vue'
import { type Failure, get, inLevel, post, sayLast } from '../src/api'
import { useLastWord } from '../src/lastword'
import { loadStart } from '../src/levels'
import { forgetConsole, fromConsole } from '../src/recognise'
import { sendFile } from '../src/screens/library/sending'
import { atClose, type Closing, leaveAll } from '../src/sending'
import { console_, here, met, nobody, stranger } from './consoles'
import { close, later, open, START } from './page'

beforeEach(async () => {
  vi.useFakeTimers({ now: new Date('2026-12-22T15:00:00Z'), toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
  await met()
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
const codeOf = (asked: Promise<unknown>) => asked.then(() => 'none', (error: unknown) => (error as Failure).code)
const waits = (ms: number) => { vi.setSystemTime(Date.now() + ms) }
const DRAFT = inLevel('acme', 'queries', 'new', 'draft')

it('believes its own console, and asks no more than what is asked for while the last proof is new', async () => {
  expect(await get('/api/x')).toEqual({ mine: true })
  expect(await get('/api/y')).toEqual({ mine: true })
  expect(here.came.map(({ path, cookie }) => [path, cookie])).toEqual([['/api/x', true], ['/api/y', true]])
  expect(new Set(here.came.map(({ question }) => question)).size).toBe(2) // a word is used once
})
it('asks who is there before anything typed goes out, however new the last proof is: without the cookie and without a word of it', async () => {
  await post(DRAFT, { sql: 'select 1' })
  await post(DRAFT, { sql: 'select 2' })
  expect(here.came.map(({ path, cookie, body }) => [path, cookie, body])).toEqual([
    ['/api/start', false, null], [DRAFT, true, '{"sql":"select 1"}'],
    ['/api/start', false, null], [DRAFT, true, '{"sql":"select 2"}'],
  ])
})
it('and before anything else after a tenth of a second', async () => {
  waits(99)
  await get('/api/x')
  waits(100)
  await get('/api/y')
  expect(here.came.map(({ path, cookie }) => [path, cookie])).toEqual([['/api/x', true], ['/api/start', false], ['/api/y', true]])
})
it('follows nobody elsewhere, and takes no answer that the browser kept', async () => {
  await get('/api/x')
  await post(DRAFT, {})
  expect(here.came.map(({ redirect, cache }) => [redirect, cache])).toEqual(here.came.map(() => ['error', 'no-store']))
  expect(here.came).toHaveLength(3)
})
it('asks once for all that is asked at the same moment', async () => {
  waits(5000)
  await Promise.all([get('/api/a'), get('/api/b'), post(DRAFT, {})])
  expect(here.came.map(({ path }) => path).sort()).toEqual(['/api/a', '/api/b', DRAFT, '/api/start'].sort())
})
it.each([['another program', stranger], ['a console of another home', console_('beta')], ['one that passes the question on to a console elsewhere', console_('acme', { origin: 'http://127.0.0.1:23456' })]])(
  'sends %s neither a cookie nor a word, and says so', async (_who, other) => {
    waits(1000)
    here.at = other
    expect(await codeOf(post(DRAFT, { sql: 'a password' }))).toBe('NOT_THE_CONSOLE')
    expect(await codeOf(get('/api/x'))).toBe('NOT_THE_CONSOLE')
    expect(here.came.map(({ path, cookie, body }) => [path, cookie, body])).toEqual([['/api/start', false, null], ['/api/start', false, null]])
  })
it('sends one that took the address just now no typed word, also when it was proven the very moment before', async () => {
  here.at = stranger
  expect(await codeOf(post(DRAFT, { sql: 'a password' }))).toBe('NOT_THE_CONSOLE')
  expect(here.came.map(({ body, cookie }) => [body, cookie])).toEqual([[null, false]])
})
it('believes no answer of one that came just now, and sends it nothing more', async () => {
  here.at = stranger
  expect(await codeOf(get('/api/x'))).toBe('NOT_THE_CONSOLE')
  expect(await codeOf(post(DRAFT, { sql: 'a password' }))).toBe('NOT_THE_CONSOLE')
  expect(here.came.map(({ body, cookie }) => [body, cookie])).toEqual([[null, true], [null, false]])
})
it('asks who is there after a request that got no answer, however new the last proof is', async () => {
  here.at = nobody
  expect(await codeOf(get('/api/x'))).toBe('CONSOLE_STOPPED')
  here.at = stranger
  expect(await codeOf(post(DRAFT, { sql: 'a password' }))).toBe('NOT_THE_CONSOLE')
  expect(here.came.at(-1)).toMatchObject({ path: '/api/start', cookie: false, body: null })
})
it('counts on no proof that was asked for before nobody answered', async () => {
  let answers = () => {}
  const ours = here.at
  here.at = (one) => (one.path === '/api/slow' ? new Promise((ok) => { answers = () => { ok(ours(one)) } }) : nobody(one))
  const slow = get('/api/slow')
  await get('/api/x').catch(() => {})
  answers()
  await slow
  here.came = []
  here.at = stranger
  await codeOf(post(DRAFT, { sql: 'a password' }))
  expect(here.came).toMatchObject([{ path: '/api/start', cookie: false }])
})
it('goes on with the console that was started again, once the browser is let in', async () => {
  waits(60_000)
  here.at = console_('acme', { isLetIn: false })
  expect(await codeOf(post(DRAFT, { sql: 'select 1' }))).toBe('NO_TOKEN')
  await post(DRAFT, {}).catch(({ hint }: Failure) => { expect(hint).toMatch(/newest link .* this page then goes on/) })
  here.at = console_('acme')
  expect(await post(DRAFT, { sql: 'select 1' })).toEqual({ mine: true })
})
it('keeps the number it was given first: another home’s console can’t hand it a new one', async () => {
  waits(1000)
  here.at = console_('beta')
  expect(await codeOf(loadStart())).toBe('NOT_THE_CONSOLE')
  here.at = console_('acme')
  await loadStart()
  waits(1000)
  expect(await get('/api/x')).toEqual({ mine: true })
})
it('takes no first answer that has no number for it', async () => {
  forgetConsole()
  here.at = console_('acme', { said: { page: undefined } })
  expect(await codeOf(loadStart())).toBe('UNREADABLE_ANSWER')
})
it('counts on no proof while the clock went back, or a computer slept', async () => {
  waits(-60_000)
  await get('/api/x')
  expect(here.came.map(({ path }) => path)).toEqual(['/api/start', '/api/x'])
})
it('gives up a question whose reader left, and one that nobody answers', async () => {
  waits(1000)
  here.at = () => new Promise(() => {}) // it takes the request, and says nothing
  const left = new AbortController()
  const asked = codeOf(get('/api/x', {}, left.signal).catch(() => { throw Object.assign(new Error(), { code: 'LEFT' }) }))
  left.abort()
  expect(await asked).toBe('LEFT')
  expect(here.came).toHaveLength(1)
})
it('says that a tab at another address than usual can’t go on', async () => {
  here.at = console_('acme', { said: { address: { usual: 'http://127.0.0.1:20001/', why: 'program', said: 'taken' } } })
  await loadStart()
  here.at = nobody
  await get('/api/x').catch(({ hint }: Failure) => { expect(hint).toMatch(/another address then, so copy/) })
  here.at = console_('acme')
  await loadStart()
  here.at = nobody
  await get('/api/x').catch(({ hint }: Failure) => { expect(hint).toMatch(/its link in this browser: this page then goes on/) })
  expect.assertions(2)
})
it('loads its own code from its own console alone, and asks for that each time', async () => {
  const load = vi.fn(() => Promise.resolve('code'))
  expect(await fromConsole(load)).toBe('code')
  expect(here.came).toHaveLength(1)
  here.at = stranger
  await expect(fromConsole(load)).rejects.toThrow('another program')
  expect(load).toHaveBeenCalledTimes(1)
})

// -- as the browser's page closes -----------------------------------------------------------------

/** A text that is typed and not sent. */
function typed(): Closing {
  const one: Closing = {
    fails: () => false,
    leftAt: () => DRAFT, closing: () => ({ body: { sql: 'typed last' }, safe: true }), closed: () => {}, waits: () => true, told: () => false,
    again: () => Promise.resolve(), hurry: () => {}, goOn: () => {},
  }
  atClose(one, true)
  return one
}
const closes = (type: 'beforeunload' | 'pagehide') => {
  const event = new Event(type, { cancelable: true })
  leaveAll(event)
  return event.defaultPrevented
}
/** Three seconds with nothing else asked. */
async function quiet(): Promise<void> {
  // a proof is worked out beside the clock of the test, and the next question waits for it
  const verify = crypto.subtle.verify.bind(crypto.subtle)
  let proven = 0
  const spy = vi.spyOn(crypto.subtle, 'verify').mockImplementation((...given) => verify(...given).finally(() => { proven += 1 }))
  for (let i = 0; i < 9; i += 1) {
    await vi.advanceTimersByTimeAsync(350)
    do await new Promise((over) => setImmediate(over)); while (proven < here.came.length)
  }
  spy.mockRestore()
}
it('keeps knowing its console while something waits, so that what was typed last goes with a page that closes', async () => {
  const one = typed()
  await quiet()
  expect(here.came.every(({ cookie }) => !cookie)).toBe(true)
  expect(here.came.length).toBeGreaterThan(3)
  here.came = []
  expect(closes('beforeunload')).toBe(false)
  expect(here.came).toMatchObject([{ path: DRAFT, cookie: true, body: '{"sql":"typed last"}' }])
  atClose(one, false)
})
it('asks no more once nothing waits, however often something did', async () => {
  const before = vi.getTimerCount()
  for (let i = 0; i < 3; i += 1) atClose(typed(), false)
  expect(vi.getTimerCount()).toBe(before)
  await vi.advanceTimersByTimeAsync(5000)
  expect(here.came).toEqual([])
})
it('does not ask on and on while nobody answers', async () => {
  const one = typed()
  here.at = nobody
  await get('/api/x').catch(() => {})
  await vi.advanceTimersByTimeAsync(10_000)
  expect(here.came).toHaveLength(1)
  atClose(one, false)
})
it('asks to stay, and sends nothing, when it can’t know who is there', async () => {
  const one = typed()
  const closed = vi.spyOn(one, 'closed')
  waits(3000)
  here.at = stranger
  expect(closes('beforeunload')).toBe(true)
  closes('pagehide')
  sayLast('/api/calls/seen', { ids: [] })
  await new Promise((over) => setImmediate(over))
  expect(here.came.filter(({ cookie, body }) => cookie || body)).toEqual([]) // who is there is all it asks
  expect(closed.mock.calls).toEqual([]) // nor does it take its text for sent
  atClose(one, false)
})

const END = inLevel('acme', 'cursors', 'C', 'end')
/** A part of the page that has something to say as it goes. */
function shown() {
  const has = ref(true)
  const says = vi.fn(() => { if (has.value) sayLast(END, { why: 'left' }); has.value = false })
  const app = createApp(defineComponent({ setup() { useLastWord(() => has.value, says); return () => null } }))
  app.mount(document.createElement('div'))
  return { has, says, app }
}
const goes = (type: 'beforeunload' | 'pagehide') => window.dispatchEvent(new Event(type, { cancelable: true }))
it.each(['beforeunload', 'pagehide'] as const)('a page that closes says what it has to, however long nothing was asked: at %s', async (how) => {
  const { app } = shown()
  await quiet()
  expect(here.came.length).toBeGreaterThan(3)
  expect(here.came.every(({ cookie, body }) => !cookie && !body)).toBe(true)
  here.came = []
  goes(how)
  expect(here.came).toMatchObject([{ path: END, cookie: true, body: '{"why":"left"}' }])
  goes('pagehide')
  expect(here.came).toHaveLength(1)
  app.unmount()
})
it('asks nobody to prove itself for a page that has nothing to say, or was left', async () => {
  const before = vi.getTimerCount()
  const { has, app } = shown()
  has.value = false
  await quiet()
  has.value = true
  app.unmount()
  await quiet()
  expect([here.came, vi.getTimerCount()]).toEqual([[], before])
})
it('says nothing while the browser asks whether to stay', () => {
  const { says, app } = shown()
  const stays = (event: Event) => { event.preventDefault() }
  window.addEventListener('beforeunload', stays)
  goes('beforeunload')
  window.removeEventListener('beforeunload', stays)
  expect(says).not.toHaveBeenCalled()
  goes('beforeunload')
  expect(says).toHaveBeenCalledTimes(1)
  app.unmount()
})
it('what is said as another screen shows comes to the console, once that has proved itself', async () => {
  waits(5000)
  sayLast(END, { why: 'left' })
  await vi.waitFor(() => { expect(here.came).toHaveLength(2) })
  expect(here.came).toMatchObject([{ path: '/api/start', cookie: false, body: null }, { path: END, cookie: true, body: '{"why":"left"}' }])
  waits(5000)
  here.at = stranger
  sayLast(END, { why: 'left' })
  await vi.waitFor(() => { expect(here.came).toHaveLength(3) })
  await new Promise((over) => setImmediate(over))
  expect(here.came.slice(2)).toMatchObject([{ path: '/api/start', cookie: false, body: null }])
})

// -- a file ---------------------------------------------------------------------------------------

it('sends no file to a stranger, and believes none that says it has one', async () => {
  const sent: string[] = []
  let proof: string | null = null
  vi.stubGlobal('XMLHttpRequest', class {
    upload = {}
    status = 200
    responseText = '{"file":{}}'
    onload?: () => void
    open() { /* it goes */ }
    setRequestHeader(name: string) { sent.push(name) }
    getResponseHeader() { return proof }
    send() { sent.push('the file'); this.onload?.() }
  })
  proof = 'f'.repeat(64)
  expect(await codeOf(sendFile('acme', new Blob(['x']), { name: 'x.txt' }).answer)).toBe('NOT_THE_CONSOLE')
  expect(sent).toEqual(['Content-Type', 'Toft-Page', 'Toft-Once', 'the file'])
  here.at = stranger
  expect(await codeOf(sendFile('acme', new Blob(['x']), { name: 'x.txt' }).answer)).toBe('NOT_THE_CONSOLE')
  expect(sent).toHaveLength(4)
})

// -- on the page ----------------------------------------------------------------------------------

it('says on the page that the console is not at its usual address, until that is read', async () => {
  const said = 'The usual address, http://127.0.0.1:20001/, has another console of this home, which runs already.'
  const page = await open('/l/acme/runs', { '/api/start': { ...START, address: { usual: 'http://127.0.0.1:20001/', why: 'console', said } } })
  try {
    await later(60_000)
    expect(page.the('.notice', 'Notice').textContent).toContain(said)
    await page.press('Alt+H')
    await later(60_000) // it is asked for again meanwhile
    expect(page.all('.notice')).toEqual([])
  } finally { close() }
})
it('says nothing of an address that is the usual one', async () => {
  const page = await open('/l/acme/runs', { '/api/start': { ...START, address: { usual: null, why: null, said: null } } })
  try {
    expect(page.all('.notice')).toEqual([])
  } finally { close() }
})
