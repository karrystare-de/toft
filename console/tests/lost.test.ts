// A change that the console made, and whose answer got lost: the connection broke before it came. The
// page asks for it once more with the key that it sent the change with, for which the console does
// nothing twice (src/toft/console/answered.py). When no answer comes then either, nobody can tell
// whether it was done: no screen says that it was not.
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { allSent, type Failure, failureOf, forgetSent, get, inLevel, onUnsure, post } from '../src/api'
import { forgetConsole, newKey } from '../src/recognise'
import { type Added } from '../src/screens/library/shapes'
import { sendFile, Stopped } from '../src/screens/library/sending'
import { isNotRun } from '../src/sending'
import { type Answers, type Came, console_, here, json, met, nobody, stranger } from './consoles'

const ARCHIVE = inLevel('acme', 'artifacts', 'D1', 'status')
const looked = vi.fn()
beforeEach(async () => {
  looked.mockClear()
  onUnsure(looked)
  forgetSent()
  await met()
})
afterEach(() => { vi.unstubAllGlobals() })

const why = (asked: Promise<unknown>): Promise<Failure> => asked.then(() => { throw new Error('it was answered') }, failureOf)
const isAsked = ({ path }: Came) => path === ARCHIVE
const changes = () => here.came.filter(isAsked)
/** The console does what it is asked, and its answers to the first `times` changes get lost. */
const loses = (times: number, how: Answers = nobody, then: Answers = console_('acme')): Answers => {
  let left = times
  return (came) => (isAsked(came) && left-- > 0 ? how(came) : then(came))
}
/** An answer whose headers came, and whose text broke off. */
const brokenOff: Answers = async (came) => {
  const { headers } = await console_('acme')(came)
  return new Response(new ReadableStream({ start: (it) => { it.error(new TypeError('network error')) } }), { headers })
}
/** After the change was sent, whoever is there `next` answers. */
const goneThen = (next: Answers): Answers => {
  let is = console_('acme')
  return (came) => {
    if (!isAsked(came)) return is(came)
    is = next
    return nobody(came)
  }
}

it('gives each change a key of its own, of what the console said just now, and what is only read none', async () => {
  await post(ARCHIVE, { status: 'archived' })
  await post(ARCHIVE, { status: 'archived' })
  await get('/api/x')
  const [first, second] = changes().map(({ once }) => once)
  expect(first).toMatch(/^a{16}\.\d+\.[0-9a-f]{32}$/)
  expect(second).toMatch(/^a{16}\.\d+\.[0-9a-f]{32}$/)
  expect(second).not.toBe(first)
  expect(here.came.filter((came) => !isAsked(came)).map(({ once }) => once)).toEqual([null, null, null])
})

it.each([['did not come', nobody], ['broke off', brokenOff]])('asks for an answer that %s once more, with the same key, and says nothing of it', async (_how, how) => {
  here.at = loses(1, how)
  expect(await post(ARCHIVE, { status: 'archived' })).toEqual({ mine: true })
  expect(here.came.map(({ path, cookie, body }) => [path, cookie, body])).toEqual([
    ['/api/start', false, null], [ARCHIVE, true, '{"status":"archived"}'],
    ['/api/start', false, null], [ARCHIVE, true, '{"status":"archived"}'], // it is asked who it is before each
  ])
  expect(new Set(changes().map(({ once }) => once)).size).toBe(1)
  expect(looked).not.toHaveBeenCalled()
})
it('does not ask on and on, says that it can’t tell, and has the page look again', async () => {
  here.at = loses(9)
  const failure = await why(post(ARCHIVE, {}))
  expect(failure).toMatchObject({ code: 'CONSOLE_STOPPED', unsure: true, message: 'the connection broke before the console said what came of this' })
  expect(failure.hint).toMatch(/^It may be done or not: look at what shows here before you do it again\. If the console is gone, start it again with toft console/)
  expect(changes()).toHaveLength(2)
  expect(looked).toHaveBeenCalledTimes(1)
})
it('says so too when nobody is there any more', async () => {
  here.at = goneThen(nobody)
  expect(await why(post(ARCHIVE, {}))).toMatchObject({ code: 'CONSOLE_STOPPED', unsure: true })
  expect(changes()).toHaveLength(1)
  expect(looked).toHaveBeenCalledTimes(1)
})
it('sends it to nobody else who took the address meanwhile, and does not say that nothing was sent', async () => {
  here.at = goneThen(stranger)
  const failure = await why(post(ARCHIVE, { status: 'archived' }))
  expect(failure).toMatchObject({ code: 'NOT_THE_CONSOLE', unsure: true })
  expect(failure.hint).toMatch(/^It may be done or not: .* don't open its page/)
  expect(failure.hint).not.toContain('Nothing')
  expect(here.came.at(-1)).toMatchObject({ path: '/api/start', cookie: false, body: null })
})
it('believes no other program that answers in its place, nor the time it says', async () => {
  const evil: Answers = () => json({ kept: true, mine: false }, 200, { 'Toft-Here': 'f'.repeat(64), 'Toft-Now': `${'e'.repeat(16)}.1` })
  here.at = loses(1, evil)
  expect(await post(ARCHIVE, {})).toEqual({ mine: true })
  here.at = loses(9, evil)
  expect(await why(post(ARCHIVE, {}))).toMatchObject({ code: 'NOT_THE_CONSOLE', unsure: true })
  sends()
  here.at = (came) => (isFile(came) ? evil(came) : console_('acme')(came))
  expect(await why(send())).toMatchObject({ code: 'NOT_THE_CONSOLE', unsure: true })
  expect(newKey()).toMatch(/^a{16}\./)
  expect(looked).toHaveBeenCalledTimes(2)
})
it.each([['the browser asked it again by itself', (came: Came) => console_('acme', { isLetIn: false, start: 'b'.repeat(16) })(came)], ['the page did', nobody]])(
  'can’t tell when the console was started again before it answered: %s', async (_who, first) => {
    const restarted = console_('acme', { isLetIn: false, start: 'b'.repeat(16) })
    let is = console_('acme')
    here.at = (came) => {
      if (!isAsked(came) || is === restarted) return is(came)
      is = restarted
      return first(came)
    }
    const failure = await why(post(ARCHIVE, {}))
    expect(failure).toMatchObject({ code: 'NO_TOKEN', unsure: true, message: 'the console was started again before it said what came of this' })
    expect(failure.hint).toMatch(/newest link .* It may be done or not/)
    expect(looked).toHaveBeenCalledTimes(1)
  })
it('knows that nothing was done when the console did not let it in, or was gone before', async () => {
  here.at = console_('acme', { isLetIn: false })
  expect(await why(post(ARCHIVE, {}))).toMatchObject({ code: 'NO_TOKEN', unsure: false, message: 'the console was started again, and this browser is not let in yet' })
  here.at = nobody
  expect(await why(post(ARCHIVE, {}))).toMatchObject({ code: 'CONSOLE_STOPPED', unsure: false, message: 'the console does not answer' })
  expect(changes()).toHaveLength(1)
  expect(looked).not.toHaveBeenCalled()
})
it('says what the console says: that it can’t tell, or why it did not do it', async () => {
  const said = { code: 'ANSWER_UNKNOWN', message: 'the console can’t tell', hint: 'Look.' }
  here.at = loses(9, async (came) => json({ error: said }, 409, Object.fromEntries((await console_('acme')(came)).headers)))
  const failure = await why(post(ARCHIVE, {}))
  expect(failure).toMatchObject({ ...said, unsure: true })
  expect(isNotRun(failure)).toBe(true) // whoever sends a text until it is kept goes on
  expect(looked).toHaveBeenCalledTimes(1)
  said.code = 'NOT_THAT'
  expect(await why(post(ARCHIVE, {}))).toMatchObject({ code: 'NOT_THAT', unsure: false })
  expect(changes()).toHaveLength(2)
  expect(looked).toHaveBeenCalledTimes(1)
})
it('can’t tell from an answer that it can’t read', async () => {
  here.at = loses(1, async (came) => new Response('<html>', { headers: (await console_('acme')(came)).headers }))
  expect(await why(post(ARCHIVE, {}))).toMatchObject({ code: 'UNREADABLE_ANSWER', unsure: true })
})
it('can’t tell it either where toft was updated meanwhile, which is why it can’t be read', async () => {
  const newer = console_('acme', { said: { version: 'of another toft' } })
  here.at = loses(1, async (came) => new Response('<html>', { headers: (await newer(came)).headers }), newer)
  expect(await why(post(ARCHIVE, {}))).toMatchObject({ code: 'PAGE_IS_OLDER', unsure: true })
  expect(looked).toHaveBeenCalledTimes(1)
})

it('asks again for one that can be given up as well, until that is, and has its own words for it', async () => {
  here.at = loses(1)
  expect(await post(ARCHIVE, {}, { signal: new AbortController().signal })).toEqual({ mine: true })
  here.at = loses(9)
  expect(await why(post(ARCHIVE, {}, { signal: new AbortController().signal }))).toMatchObject({ message: 'the console does not answer', unsure: true })
  expect(looked).not.toHaveBeenCalled() // it is sent until it is kept, or only read
  here.came = []
  const given = new AbortController()
  here.at = loses(9, (came) => { given.abort(new Error('left')); return nobody(came) })
  await expect(post(ARCHIVE, {}, { signal: given.signal })).rejects.toThrow('left')
  expect(changes()).toHaveLength(1)
})
it('asks no more as the browser’s page closes', async () => {
  await get('/api/x')
  here.at = loses(9)
  await why(post(ARCHIVE, {}, { keepalive: true }))
  expect(changes().map(({ once }) => once)).toEqual([expect.stringMatching(/^a{16}\./)])
})
it('does nothing twice for a console that says nothing to make a key of', async () => {
  forgetConsole(true)
  here.at = loses(1)
  expect(await why(post(ARCHIVE, {}))).toMatchObject({ code: 'CONSOLE_STOPPED', unsure: true })
  expect(changes().map(({ once }) => once)).toEqual([null])
})
it('counts a change as being sent until its second answer came', async () => {
  let answers = () => {}
  const ours = console_('acme')
  here.at = loses(1, nobody, (came) => (isAsked(came) ? new Promise((ok) => { answers = () => { ok(ours(came)) } }) : ours(came)))
  const sent = post(ARCHIVE, {})
  await vi.waitFor(() => { expect(changes()).toHaveLength(2) })
  expect(await allSent(5)).toBe(false)
  answers()
  await sent
  expect(await allSent(1000)).toBe(true)
})

// -- a file ---------------------------------------------------------------------------------------

/** A browser that sends files to whoever is `here`. `whole`: how many times it has sent all of it
 * before the connection breaks, or its reader stops it. */
function sends(whole = 9): void {
  vi.stubGlobal('XMLHttpRequest', class {
    upload: { onload?: () => void } = {}
    status = 0
    responseText = ''
    onload?: () => void
    onerror?: () => void
    onabort?: () => void
    #path = ''
    #headers = new Headers()
    #said = new Headers()
    open(_method: string, path: string) { [this.#path, this.#headers] = [path, new Headers()] }
    setRequestHeader(name: string, value: string) { this.#headers.set(name, value) }
    getResponseHeader(name: string) { return this.#said.get(name) }
    abort() { this.onabort?.() }
    async send(all: Blob) {
      const came: Came = { path: this.#path, method: 'POST', cookie: true, body: await all.text(), question: this.#headers.get('Toft-Page'), once: this.#headers.get('Toft-Once') }
      here.came.push(came)
      if (whole-- > 0) this.upload.onload?.()
      try {
        const answer = await here.at(came)
        this.#said = answer.headers
        this.status = answer.status
        this.responseText = await answer.text()
        this.onload?.()
      } catch {
        this.onerror?.()
      }
    }
  })
}
const SEND = inLevel('acme', 'library', 'send')
const isFile = ({ path }: Came) => path === SEND
const send = (file: Blob = new Blob(['what is in it'])): Promise<Added> => sendFile('acme', file, { name: 'x.txt' }).answer
const losesFiles = (times: number, then: Answers = console_('acme')): Answers => {
  let left = times
  return (came) => (isFile(came) && left-- > 0 ? nobody(came) : then(came))
}
it('sends a file once more whose answer got lost, with the same key', async () => {
  sends()
  here.at = losesFiles(1)
  expect(await send()).toEqual({ mine: true })
  const files = here.came.filter(isFile)
  expect(files.map(({ body }) => body)).toEqual(['{"name":"x.txt"}\nwhat is in it', '{"name":"x.txt"}\nwhat is in it'])
  expect(files[0]?.once).toMatch(/^a{16}\.\d+\.[0-9a-f]{32}$/)
  expect(files[1]?.once).toBe(files[0]?.once)
  expect(here.came.map(({ path }) => path)).toEqual(['/api/start', SEND, '/api/start', SEND])
})
it('sends no file twice to a console that says nothing to make a key of', async () => {
  forgetConsole(true)
  sends()
  here.at = losesFiles(1)
  expect(await why(send())).toMatchObject({ code: 'CONSOLE_STOPPED', unsure: true })
  expect(here.came.filter(isFile).map(({ once }) => once)).toEqual([null])
})
it('can’t tell whether a file is there whose answer got lost twice, or whose console is gone', async () => {
  sends()
  here.at = losesFiles(9)
  expect(await why(send())).toMatchObject({ code: 'CONSOLE_STOPPED', unsure: true, message: 'the connection broke before the console said what came of this' })
  expect(here.came.filter(isFile)).toHaveLength(2)
  let is = console_('acme')
  here.at = (came) => {
    if (isFile(came)) is = nobody
    return is(came)
  }
  expect(await why(send())).toMatchObject({ code: 'CONSOLE_STOPPED', unsure: true })
  expect(here.came.filter(isFile)).toHaveLength(3)
  expect(looked).toHaveBeenCalledTimes(2)
})
// a file that went whole may have been stored before it was changed: that the browser can't read it any
// more says only that it can't be sent again
it.each([
  [false, 'the browser could not read the file to its end, so nothing of it was kept'],
  [true, 'the connection broke before the console said what came of this, and the file can’t be read any more to ask again'],
])('knows that a file is not there which the browser can’t read, unless all of it had gone: %s', async (isAll, message) => {
  sends(isAll ? 9 : 0)
  here.at = losesFiles(9)
  const moved = new Blob(['what is in it'])
  moved.slice = () => ({ arrayBuffer: () => Promise.reject(new DOMException('gone', 'NotReadableError')) }) as unknown as Blob
  expect(await why(send(moved))).toMatchObject({ code: 'FILE_NOT_SENT', message, unsure: isAll })
  expect(here.came.filter(isFile)).toHaveLength(1)
  expect(looked).toHaveBeenCalledTimes(Number(isAll))
})
/** Stop it when it has come for the `nth` time, or before it is sent; what is said of it. */
async function stopAt(nth: number): Promise<unknown> {
  const one = sendFile('acme', new Blob(['what is in it']), { name: 'x.txt' })
  let times = 0
  const { at } = here
  here.at = (came) => {
    if (!isFile(came) || ++times < nth) return at(came)
    one.stop()
    return new Promise(() => undefined)
  }
  if (!nth) one.stop()
  return one.answer.then(() => 'it was answered', (error: unknown) => (error instanceof Stopped ? 'stopped' : failureOf(error).unsure))
}
it.each([[9, 0, 'stopped'], [0, 1, 'stopped'], [9, 1, true], [0, 2, 'stopped'], [1, 2, true]])(
  'knows that a file is not there that was stopped, unless a try had sent all of it: %i did, stopped at try %i', async (whole, nth, says) => {
    sends(whole)
    here.at = losesFiles(1)
    expect(await stopAt(nth)).toBe(says)
    expect(here.came.filter(isFile)).toHaveLength(nth)
  })
it('knows it too of one that was stopped before it was sent again', async () => {
  for (const [whole, says] of [[0, 'stopped'], [1, true]] as const) {
    sends(whole)
    const one = sendFile('acme', new Blob(['what is in it']), { name: 'x.txt' })
    const ours = console_('acme')
    let isLost = false
    here.at = (came) => {
      if (isFile(came)) { isLost = true; return nobody(came) }
      if (isLost) one.stop() // it is asked who it is, before the file goes again
      return ours(came)
    }
    here.came = []
    expect(await one.answer.catch((error: unknown) => (error instanceof Stopped ? 'stopped' : failureOf(error).unsure))).toBe(says)
    expect(here.came.filter(isFile)).toHaveLength(1)
  }
})
