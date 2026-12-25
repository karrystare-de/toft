// Whom a page that stayed open sends anything to, and whose answers it takes, once another program
// may be at the console's address. The proofs are worked out here as the design has them, and as
// tests/unit/console/test_address.py does for the console.
import { createHmac, randomBytes } from 'node:crypto'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { type Failure, get, inLevel, post, sayLast } from '../src/api'
import { loadStart } from '../src/levels'
import { forgetConsole, fromConsole } from '../src/recognise'
import { sendFile } from '../src/screens/library/sending'
import { atClose, type Closing, leaveAll } from '../src/sending'
import { close, later, open, START } from './page'

interface Came { path: string; method: string; cookie: boolean; body: string | null; question: string | null }
type Answers = (came: Came) => Response | Promise<Response>
let came: Came[] = []
let at: Answers = () => { throw new TypeError('Failed to fetch') }

const json = (body: object, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers })
/** A console: `home` is its home's key. One that was started again knows the pages of before. */
function console_(home: string, more: { isLetIn?: boolean; origin?: string; said?: object } = {}): Answers {
  const keyOf = (id: string) => createHmac('sha256', home).update(id).digest('hex')
  return ({ path, question, cookie }) => {
    const [id = '', word = ''] = question?.split('.') ?? []
    const proof = createHmac('sha256', Buffer.from(keyOf(id), 'hex')).update(`${more.origin ?? location.origin} ${word}`).digest('hex')
    const headers: Record<string, string> = question ? { 'Toft-Here': proof } : {}
    if (!cookie || more.isLetIn === false) return json({ error: { code: 'NO_TOKEN', message: 'not let in', hint: 'Open it.' } }, 403, headers)
    const page = randomBytes(16).toString('hex')
    return json(path === '/api/start' ? { ...START, page: { id: page, key: keyOf(page) }, address: { usual: null, why: null, said: null }, ...more.said } : { mine: true }, 200, headers)
  }
}
/** Another program, which answers whatever it is asked. */
const stranger: Answers = () => json({ kept: true, mine: false })
const nobody: Answers = () => { throw new TypeError('Failed to fetch') }

beforeEach(async () => {
  vi.useFakeTimers({ now: new Date('2026-12-22T15:00:00Z'), toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] })
  forgetConsole()
  came = []
  vi.stubGlobal('fetch', async (path: string, init: RequestInit = {}) => {
    const headers = new Headers(init.headers)
    const one: Came = { path, method: init.method ?? 'GET', cookie: init.credentials !== 'omit', body: init.body ? String(init.body) : null, question: headers.get('Toft-Page') }
    came.push(one)
    const answer = await at(one)
    init.signal?.throwIfAborted()
    return answer
  })
  at = console_('acme')
  await loadStart()
  came = []
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
const codeOf = (asked: Promise<unknown>) => asked.then(() => 'none', (error: unknown) => (error as Failure).code)
const waits = (ms: number) => { vi.setSystemTime(Date.now() + ms) }
const DRAFT = inLevel('acme', 'queries', 'new', 'draft')

it('believes its own console, and asks it no more than the question itself while the last proof is new', async () => {
  expect(await get('/api/x')).toEqual({ mine: true })
  expect(await post(DRAFT, { sql: 'select 1' })).toEqual({ mine: true })
  expect(came.map(({ path, cookie }) => [path, cookie])).toEqual([['/api/x', true], [DRAFT, true]])
  expect(new Set(came.map(({ question }) => question)).size).toBe(2) // a word is used once
})
it('asks who is there first after a second, without the cookie and with nothing that was typed', async () => {
  waits(1000)
  await post(DRAFT, { sql: 'select 1' })
  expect(came.map(({ path, cookie, body }) => [path, cookie, body])).toEqual([
    ['/api/start', false, null], [DRAFT, true, '{"sql":"select 1"}'],
  ])
})
it('asks once for all that is asked at the same moment', async () => {
  waits(5000)
  await Promise.all([get('/api/a'), get('/api/b'), post(DRAFT, {})])
  expect(came.map(({ path }) => path).sort()).toEqual(['/api/a', '/api/b', DRAFT, '/api/start'].sort())
})
it.each([['another program', stranger], ['a console of another home', console_('beta')], ['one that passes the question on to a console elsewhere', console_('acme', { origin: 'http://127.0.0.1:23456' })]])(
  'sends %s neither a cookie nor a word, and says so', async (_who, other) => {
    waits(1000)
    at = other
    expect(await codeOf(post(DRAFT, { sql: 'a password' }))).toBe('NOT_THE_CONSOLE')
    expect(await codeOf(get('/api/x'))).toBe('NOT_THE_CONSOLE')
    expect(came.map(({ path, cookie, body }) => [path, cookie, body])).toEqual([['/api/start', false, null], ['/api/start', false, null]])
  })
it('believes no answer of one that came within that second, and sends it nothing more', async () => {
  at = stranger
  expect(await codeOf(get('/api/x'))).toBe('NOT_THE_CONSOLE')
  expect(await codeOf(post(DRAFT, { sql: 'a password' }))).toBe('NOT_THE_CONSOLE')
  expect(came.map(({ body, cookie }) => [body, cookie])).toEqual([[null, true], [null, false]])
})
it('asks who is there after a request that got no answer, however new the last proof is', async () => {
  at = nobody
  expect(await codeOf(get('/api/x'))).toBe('CONSOLE_STOPPED')
  at = stranger
  expect(await codeOf(post(DRAFT, { sql: 'a password' }))).toBe('NOT_THE_CONSOLE')
  expect(came.at(-1)).toMatchObject({ path: '/api/start', cookie: false, body: null })
})
it('counts on no proof that was asked for before nobody answered', async () => {
  let answers = () => {}
  const ours = at
  at = (one) => (one.path === '/api/slow' ? new Promise((ok) => { answers = () => { ok(ours(one)) } }) : nobody(one))
  const slow = get('/api/slow')
  await get('/api/x').catch(() => {})
  answers()
  await slow
  came = []
  at = stranger
  await codeOf(post(DRAFT, { sql: 'a password' }))
  expect(came).toMatchObject([{ path: '/api/start', cookie: false }])
})
it('goes on with the console that was started again, once the browser is let in', async () => {
  waits(60_000)
  at = console_('acme', { isLetIn: false })
  expect(await codeOf(post(DRAFT, { sql: 'select 1' }))).toBe('NO_TOKEN')
  await post(DRAFT, {}).catch(({ hint }: Failure) => { expect(hint).toMatch(/newest link .* this page then goes on/) })
  at = console_('acme')
  expect(await post(DRAFT, { sql: 'select 1' })).toEqual({ mine: true })
})
it('keeps the number it was given first: another home’s console can’t hand it a new one', async () => {
  waits(1000)
  at = console_('beta')
  expect(await codeOf(loadStart())).toBe('NOT_THE_CONSOLE')
  at = console_('acme')
  await loadStart()
  waits(1000)
  expect(await get('/api/x')).toEqual({ mine: true })
})
it('takes no first answer that has no number for it', async () => {
  forgetConsole()
  at = console_('acme', { said: { page: undefined } })
  expect(await codeOf(loadStart())).toBe('UNREADABLE_ANSWER')
})
it('counts on no proof while the clock went back, or a computer slept', async () => {
  waits(-60_000)
  await get('/api/x')
  expect(came.map(({ path }) => path)).toEqual(['/api/start', '/api/x'])
})
it('gives up a question whose reader left, and one that nobody answers', async () => {
  waits(1000)
  at = () => new Promise(() => {}) // it takes the request, and says nothing
  const left = new AbortController()
  const asked = codeOf(get('/api/x', {}, left.signal).catch(() => { throw Object.assign(new Error(), { code: 'LEFT' }) }))
  left.abort()
  expect(await asked).toBe('LEFT')
  expect(came).toHaveLength(1)
})
it('says that a tab at another address than usual can’t go on', async () => {
  at = console_('acme', { said: { address: { usual: 'http://127.0.0.1:20001/', why: 'program', said: 'taken' } } })
  await loadStart()
  at = nobody
  await get('/api/x').catch(({ hint }: Failure) => { expect(hint).toMatch(/another address then, so copy/) })
  at = console_('acme')
  await loadStart()
  at = nobody
  await get('/api/x').catch(({ hint }: Failure) => { expect(hint).toMatch(/its link in this browser: this page then goes on/) })
  expect.assertions(2)
})
it('loads its own code from its own console alone, and asks for that each time', async () => {
  const load = vi.fn(() => Promise.resolve('code'))
  expect(await fromConsole(load)).toBe('code')
  expect(came).toHaveLength(1)
  at = stranger
  await expect(fromConsole(load)).rejects.toThrow('another program')
  expect(load).toHaveBeenCalledTimes(1)
})
it('has no part of its code that is loaded in another way', () => {
  const files = (folder: string): string[] => readdirSync(folder).flatMap((name) => {
    const one = join(folder, name)
    return statSync(one).isDirectory() ? files(one) : /\.(ts|vue)$/.test(name) ? [one] : []
  })
  const loads = files('src').map((one) => [one, readFileSync(one, 'utf-8')] as const).filter(([, text]) => /[^.\w]import\(/.test(text.replace(/typeof import\(/g, '')))
  expect(loads.length).toBeGreaterThan(5)
  expect(loads.filter(([, text]) => !/lazily\(|fromConsole\(/.test(text)).map(([one]) => one)).toEqual([])
})

// -- as the browser's page closes -----------------------------------------------------------------

/** A text that is typed and not sent. */
function typed(): Closing {
  const one: Closing = {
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
it('keeps knowing its console while something waits, so that what was typed last goes with a page that closes', async () => {
  const one = typed()
  // a proof is worked out beside the clock of the test, and the next question waits for it
  const verify = crypto.subtle.verify.bind(crypto.subtle)
  let proven = 0
  const spy = vi.spyOn(crypto.subtle, 'verify').mockImplementation((...given) => verify(...given).finally(() => { proven += 1 }))
  for (let i = 0; i < 9; i += 1) { // three seconds with nothing else asked
    await vi.advanceTimersByTimeAsync(350)
    do await new Promise((over) => setImmediate(over)); while (proven < came.length)
  }
  spy.mockRestore()
  expect(came.every(({ cookie }) => !cookie)).toBe(true)
  expect(came.length).toBeGreaterThan(3)
  came = []
  expect(closes('beforeunload')).toBe(false)
  expect(came).toMatchObject([{ path: DRAFT, cookie: true, body: '{"sql":"typed last"}' }])
  atClose(one, false)
})
it('does not ask on and on while nobody answers', async () => {
  const one = typed()
  at = nobody
  await get('/api/x').catch(() => {})
  await vi.advanceTimersByTimeAsync(10_000)
  expect(came).toHaveLength(1)
  atClose(one, false)
})
it('asks to stay, and sends nothing, when it can’t know who is there', () => {
  const one = typed()
  waits(3000)
  expect(closes('beforeunload')).toBe(true)
  closes('pagehide')
  sayLast('/api/calls/seen', { ids: [] })
  expect(came).toEqual([])
  atClose(one, false)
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
  expect(sent).toEqual(['Content-Type', 'Toft-Page', 'the file'])
  at = stranger
  expect(await codeOf(sendFile('acme', new Blob(['x']), { name: 'x.txt' }).answer)).toBe('NOT_THE_CONSOLE')
  expect(sent).toHaveLength(3)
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
