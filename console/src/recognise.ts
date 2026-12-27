// Whether it is this page's own console that answers. A tab stays open while the console is
// stopped, and then any program of this computer can listen at its address, or a console of another
// home. So the page is told a number and a key with its first answer; each request says the number
// and a word used once, and the answer has to prove that it knows the key at this very address
// (src/toft/console/address.py). No answer without that is believed. The page asks for a proof first
// before whatever holds something that was typed, and before the rest when the last one is not quite
// new or a request failed: without the cookie, which the browser would give to anybody at 127.0.0.1.
//
// So nothing here asks the console's address for anything in a way of its own: `tests/ways.test.ts`
// has the few places that do ask, each with what stands before it. What this stops and what it does
// not is in the design, "The console's address".
import { shallowRef, watch } from 'vue'

export interface PageKey { id: string; key: string }

const FRESH = 100 // ms that a proof holds, for a request without anything that was typed
const LAST = 1000 // ms, for what a page says as it closes: there is no time to ask
const LONGEST = 15_000 // ms, for a proof: the console gives it before it does any work
const ASKS = 'Toft-Page'
const PROVES = 'Toft-Here'
const NOW = 'Toft-Now'
const AT = '/api/start'

/** Why nothing was asked, or an answer is not believed. */
export class Unknown extends Error {
  /** Whether somebody answered, who is not this page's console. */
  readonly stranger: boolean
  constructor(stranger: boolean) {
    super(stranger ? 'another program answers' : 'nobody answers')
    this.stranger = stranger
  }
}

let page: { id: string; key: Promise<CryptoKey> } | null = null
let now: string | null = null // this start of the console, and its time, as it said last
let provenAt = -Infinity // by the clock of the day: the other one stands still while a computer sleeps
let losses = 0 // how often nobody answered, or a stranger: a proof asked for before that is none
let asking: Promise<void> | null = null
let isBlind = false

/** Whether the console has an address that no other start of it has (`Address.why`): a tab at that
 * one can't go on. */
export const isPassing = shallowRef(false)

/** Whether the console answers and lets this browser in, as the page heard last. */
export const isThere = shallowRef(true)

/** The page's first answer has its number and key, else it is none of the console's: false. Those of
 * a later one are of no use to the page. */
export function meet(given: PageKey | undefined): boolean {
  if (page || isBlind) return true
  if (!given) return false
  page = { id: given.id, key: crypto.subtle.importKey('raw', bytesOf(given.key), { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']) }
  provenAt = Date.now()
  return true
}

/** Whether the console proved itself a moment ago: only then is something sent that can't wait for
 * a proof, as the browser's page closes. */
export const isSure = (): boolean => within(LAST)
function within(most: number): boolean {
  const age = Date.now() - provenAt
  return !page || (age >= 0 && age < most)
}

/** Wait until it is sure that the console is there; undefined when it is already. `anew`: however
 * new the last proof is, as before anything that was typed is sent, and before the console's own
 * code is loaded. What asks at the same moment shares one. Throws `Unknown`. */
export function sure(anew = false): Promise<void> | undefined {
  if (!page || (!anew && within(FRESH))) return undefined
  return (asking ??= ask().finally(() => { asking = null }))
}

/** Wait until the console has proved itself, however long it is away: for what the browser asks for
 * by itself once it has the address, such as a picture. */
export async function onceSure(): Promise<void> {
  for (;;) {
    if (!isThere.value) await new Promise<void>((back) => { const stop = watch(isThere, () => { stop(); back() }, { flush: 'sync' }) })
    try {
      return await sure(true)
    } catch { /* it is not there: `lost` said so, and it is waited for */ }
  }
}

const BEAT = 700 // ms: so often that a page can close any moment and still say something
const lasts = new Set<() => boolean>()
let beating: number | undefined
/** While `has` says that there is something to say as the page closes, have the console prove itself
 * often enough for that (`isSure`). What this gives ends it. */
export function staySure(has: () => boolean): () => void {
  if (!lasts.size) beating = window.setInterval(beat, BEAT)
  lasts.add(has)
  return () => {
    lasts.delete(has)
    if (!lasts.size) clearInterval(beating)
  }
}
/** Not one that is lost: who has something to send asks. */
function beat(): void {
  if (provenAt !== -Infinity && [...lasts].some((has) => has())) sure(true)?.catch(() => {})
}

async function ask(): Promise<void> {
  const stop = new AbortController()
  const late = window.setTimeout(() => stop.abort(), LONGEST)
  const { headers, check } = question()
  let answer: Response
  try {
    answer = await fetch(AT, { headers, credentials: 'omit', redirect: 'error', cache: 'no-store', signal: stop.signal })
  } catch {
    lost()
    throw new Unknown(false)
  } finally {
    clearTimeout(late)
  }
  await check?.((name) => answer.headers.get(name))
}

/** What a request says besides, and the check of what the headers of its answer say. */
export function question(): { headers: Record<string, string>; check?: (said: (name: string) => string | null) => Promise<void> } {
  if (!page) return { headers: {} }
  const { id, key } = page
  const word = hex(crypto.getRandomValues(new Uint8Array(16)))
  const [asked, before] = [Date.now(), losses]
  return {
    headers: { [ASKS]: `${id}.${word}` },
    check: async (said) => {
      const proof = said(PROVES)
      const proven = new TextEncoder().encode(`${location.origin} ${word}`)
      const isOurs = proof !== null && /^[0-9a-f]{64}$/.test(proof) && (await crypto.subtle.verify('HMAC', await key, bytesOf(proof), proven))
      if (!isOurs) {
        lost()
        throw new Unknown(true)
      }
      now = said(NOW)
      if (before === losses) provenAt = Math.max(provenAt, asked)
    },
  }
}
/** The header of a change's key: whatever arrives with the same key, the console does once, and gives
 * the same answer to again (src/toft/console/answered.py). */
export const ONCE = 'Toft-Once'
/** A key for one change, of what the console said last; none when it said nothing to make one of. */
export const newKey = (): string | undefined => (now ? `${now}.${hex(crypto.getRandomValues(new Uint8Array(16)))}` : undefined)
/** Whether the console was started again since the key was made. */
export const isOfBefore = (key: string): boolean => key.split('.')[0] !== now?.split('.')[0]

/** A request got no answer: who comes next at the address has to prove itself. */
export function lost(): void {
  losses += 1
  provenAt = -Infinity
  isThere.value = false
}

/** Load a part of the page: code that runs in it, so only the console's own. */
export async function fromConsole<T>(load: () => Promise<T>): Promise<T> {
  await sure(true)
  return load()
}

/** For a test: a page that starts anew knows no console. `blind`: it takes every answer. */
export function forgetConsole(blind = false): void {
  page = null
  now = null
  provenAt = -Infinity
  asking = null
  isPassing.value = false
  isThere.value = true
  isBlind = blind
}

const hex = (bytes: Uint8Array): string => [...bytes].map((byte) => byte.toString(16).padStart(2, '0')).join('')
const bytesOf = (text: string) => Uint8Array.from(text.match(/../g) ?? [], (pair) => parseInt(pair, 16))
