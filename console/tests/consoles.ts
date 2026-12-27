// Who answers at the console's address: a console, which proves who it is as the design has it, one of
// another home, another program, or nobody. Each request that came there is in `came`.
import { createHmac, randomBytes } from 'node:crypto'
import { vi } from 'vitest'
import { loadStart } from '../src/levels'
import { forgetConsole } from '../src/recognise'
import { START } from './page'

export interface Came { path: string; method: string; cookie: boolean; body: string | null; question: string | null; once: string | null; redirect?: string; cache?: string }
export type Answers = (came: Came) => Response | Promise<Response>
export const here: { came: Came[]; at: Answers } = { came: [], at: () => { throw new TypeError('Failed to fetch') } }

export const json = (body: object, status = 200, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { status, headers })
/** A console: `home` is its home's key. One that was started again knows the pages of before, and has
 * another `start`. */
export function console_(home: string, more: { isLetIn?: boolean; origin?: string; said?: object; start?: string } = {}): Answers {
  const start = more.start ?? 'a'.repeat(16)
  const keyOf = (id: string) => createHmac('sha256', home).update(id).digest('hex')
  return ({ path, question, cookie }) => {
    const [id = '', word = ''] = question?.split('.') ?? []
    const proof = createHmac('sha256', Buffer.from(keyOf(id), 'hex')).update(`${more.origin ?? location.origin} ${word}`).digest('hex')
    const headers: Record<string, string> = question ? { 'Toft-Here': proof, 'Toft-Now': `${start}.${Date.now()}` } : {}
    if (!cookie || more.isLetIn === false) return json({ error: { code: 'NO_TOKEN', message: 'not let in', hint: 'Open it.' } }, 403, headers)
    const page = randomBytes(16).toString('hex')
    return json(path === '/api/start' ? { ...START, page: { id: page, key: keyOf(page) }, address: { usual: null, why: null, said: null }, ...more.said } : { mine: true }, 200, headers)
  }
}
/** Another program, which answers whatever it is asked. */
export const stranger: Answers = () => json({ kept: true, mine: false })
export const nobody: Answers = () => { throw new TypeError('Failed to fetch') }

/** A page that just had its first answer from the console of the home `acme`. */
export async function met(): Promise<void> {
  forgetConsole()
  vi.stubGlobal('fetch', async (path: string, init: RequestInit = {}) => {
    const headers = new Headers(init.headers)
    const one: Came = { path, method: init.method ?? 'GET', cookie: init.credentials !== 'omit', body: init.body ? String(init.body) : null, question: headers.get('Toft-Page'), once: headers.get('Toft-Once'), redirect: init.redirect, cache: init.cache }
    here.came.push(one)
    const answer = await here.at(one)
    init.signal?.throwIfAborted()
    return answer
  })
  here.at = console_('acme')
  await loadStart()
  here.came = []
}
