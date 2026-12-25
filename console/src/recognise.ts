// Whether it is this page's own console that answers. A tab stays open while the console is
// stopped, and then any program of this computer can listen at its address, or a console of another
// home. So the page is told a number and a key with its first answer; each request says the number
// and a word used once, and the answer has to prove that it knows the key at this very address
// (src/toft/console/address.py). No answer without that is believed. When the last proof is older
// than a second, or a request failed, the page asks for one first: without the cookie, which the
// browser would give to anybody at 127.0.0.1, and without anything that was typed.
//
// What it stops and what it does not is in the design, "The console's address".
import { shallowRef } from 'vue'

export interface PageKey { id: string; key: string }

const FRESH = 1000 // ms that a proof holds
const LONGEST = 15_000 // ms, for a proof: the console gives it before it does any work
const ASKS = 'Toft-Page'
const PROVES = 'Toft-Here'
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
let provenAt = -Infinity // by the clock of the day: the other one stands still while a computer sleeps
let losses = 0 // how often nobody answered, or a stranger: a proof asked for before that is none
let asking: Promise<void> | null = null
let isBlind = false

/** Whether the console has an address that no other start of it has (`Address.why`): a tab at that
 * one can't go on. */
export const isPassing = shallowRef(false)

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
export function isSure(): boolean {
  const age = Date.now() - provenAt
  return !page || (age >= 0 && age < FRESH)
}

/** Wait until it is sure that the console is there; undefined when it is already. `anew`: also when
 * the last proof is a moment old, as before the console's own code is loaded. Throws `Unknown`. */
export function sure(anew = false): Promise<void> | undefined {
  if (!page || (isSure() && !anew)) return undefined
  return (asking ??= ask().finally(() => { asking = null }))
}

/** Ask again before the last proof is too old. Not one that is lost: who has something to send asks. */
export function staySure(): void {
  if (provenAt !== -Infinity) sure(true)?.catch(() => {})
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
  await check?.(answer.headers.get(PROVES))
}

/** What a request says besides, and the check of what the answer to it says. */
export function question(): { headers: Record<string, string>; check?: (proof: string | null) => Promise<void> } {
  if (!page) return { headers: {} }
  const { id, key } = page
  const word = hex(crypto.getRandomValues(new Uint8Array(16)))
  const [asked, before] = [Date.now(), losses]
  return {
    headers: { [ASKS]: `${id}.${word}` },
    check: async (proof) => {
      const said = new TextEncoder().encode(`${location.origin} ${word}`)
      const isOurs = proof !== null && /^[0-9a-f]{64}$/.test(proof) && (await crypto.subtle.verify('HMAC', await key, bytesOf(proof), said))
      if (!isOurs) {
        lost()
        throw new Unknown(true)
      }
      if (before === losses) provenAt = Math.max(provenAt, asked)
    },
  }
}
/** The proof in what an answer says. */
export const PROOF = PROVES

/** A request got no answer: who comes next at the address has to prove itself. */
export function lost(): void {
  losses += 1
  provenAt = -Infinity
}

/** Load a part of the page: code that runs in it, so only the console's own. */
export async function fromConsole<T>(load: () => Promise<T>): Promise<T> {
  await sure(true)
  return load()
}

/** For a test: a page that starts anew knows no console. `blind`: it takes every answer. */
export function forgetConsole(blind = false): void {
  page = null
  provenAt = -Infinity
  asking = null
  isPassing.value = false
  isBlind = blind
}

const hex = (bytes: Uint8Array): string => [...bytes].map((byte) => byte.toString(16).padStart(2, '0')).join('')
const bytesOf = (text: string) => Uint8Array.from(text.match(/../g) ?? [], (pair) => parseInt(pair, 16))
