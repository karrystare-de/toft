// A server that starts calls, for the pages that show how theirs go: a test says when each ends.
import type { Call } from '../src/following'
import type { Started } from '../src/screens/search/form'
import { type Answers, type Asked, refused, type ShownPage } from './page'

const AT = '/api/levels/acme'
export const TWICE = 'It asks once more: are you sure?'
type Params = Record<string, unknown>
export interface Going { operation: string; params: Params; confirmed: string[] | undefined; id: string; run: string; at: string }

export class Calls {
  readonly started: Going[] = []
  /** What each goes on as: by its id; one that is not here is not over. */
  readonly #ended = new Map<string, Partial<Started>>()
  /** What an operation asks before it starts, and those that ask once more after that. */
  readonly asks: Record<string, string[]> = {}
  readonly twice = new Set<string>()
  /** What an operation says at once, as its dry run does; by its name, `dry` for a dry run of it. */
  readonly says: Record<string, Partial<Started>> = {}
  /** Whether what goes on waits for a program, which a cancel ends. */
  waits = true
  /** What the server says of an operation while it goes on, by its name; else what `waits` says. */
  readonly going: Record<string, Partial<Started>> = {}
  logs: Record<string, string> = {}
  forgets = false
  /** Those whose end a page has shown. */
  readonly seen: string[] = []

  /** The answers of `operations`, for the page. */
  answers(...operations: string[]): Answers {
    return {
      ...Object.fromEntries(operations.map((operation) => [`POST ${AT}/commands/${operation}/start`, (asked: Asked) => this.#start(operation, asked)])),
      ...Object.fromEntries(Array.from({ length: 30 }, (_, at) => [`${AT}/started/S${at + 1}`, () => this.#now(`S${at + 1}`)])),
      ...Object.fromEntries(Array.from({ length: 30 }, (_, at) => [`${AT}/runs/R${at + 1}/log`, () => {
        const text = this.logs[`R${at + 1}`] ?? ''
        const live = !this.#ended.has(`S${at + 1}`)
        if (!live && !text) return { log: null, live, note: 'it wrote nothing to stderr' } // as the server says it
        return { log: text, start: 0, end: text.length, size: text.length, live }
      }])),
      '/api/calls': () => this.#told(),
      'POST /api/calls/seen': ({ body }: Asked) => {
        this.seen.push(...(body as { ids: string[] }).ids)
        return this.#told()
      },
    }
  }

  /** What any page is told of them: those that go on, and those that ended and no page has shown. */
  #told(): { calls: Call[] } {
    const left = this.forgets ? [] : this.started.filter(({ id }) => !this.seen.includes(id))
    return {
      calls: left.map(({ operation, params, id, run, at }) => {
        const [end, now] = [this.#ended.get(id), this.#now(id) as Started]
        return {
          id, level: 'acme', operation, dry_run: !!params.dry_run, run_id: run, began_at: at, progress: null,
          status: end ? now.status ?? '' : 'running', error: now.errors?.[0] ?? null, can_cancel: now.can_cancel ?? false,
        }
      }),
    }
  }

  #start(operation: string, { body }: Asked): object {
    const { params, confirmed } = body as { params: Params; confirmed?: string[] }
    const more = params.dry_run ? [] : this.#asks(operation, confirmed ?? [])
    if (more.length) return { problems: [], asks: more, started: null, warnings: [] }
    const at = this.started.length + 1
    this.started.push({ operation, params, confirmed, id: `S${at}`, run: `R${at}`, at: new Date().toISOString() })
    const said = this.says[params.dry_run ? `${operation} dry` : operation]
    if (said) this.#ended.set(`S${at}`, said)
    return { problems: [], asks: [], started: `S${at}`, warnings: [] }
  }

  /** As the server does it (`still_asked`): it starts once `confirmed` has every sentence. */
  #asks(operation: string, confirmed: string[]): string[] {
    const asks = this.asks[operation] ?? []
    const all = this.twice.has(operation) ? [...asks, TWICE] : asks
    if (confirmed.join() === all.join()) return []
    return confirmed.length && confirmed.join() === asks.join() ? all : asks
  }

  #now(id: string): unknown {
    const call = this.started.find((one) => one.id === id)
    if (!call || this.forgets) return refused(404, 'STARTED_NOT_FOUND', 'the console has no such call', 'See run history.')
    const end = this.#ended.get(id)
    const base = { operation: call.operation, run_id: call.run, warnings: [], ended: !!end, can_cancel: this.waits && !end }
    return end ? { status: end.errors?.length ? 'failed' : 'success', report: {}, errors: [], ...base, ...end }
      : { ...base, ...this.going[call.operation], operation: call.operation, run_id: call.run }
  }

  /** The last call of `operation`. */
  of(operation: string): Going | undefined { return this.started.filter((one) => one.operation === operation).at(-1) }
  end(operation: string, how: Partial<Started> = {}): void {
    const call = this.of(operation)
    if (!call) throw new Error(`${operation} was not started: ${this.started.map((one) => one.operation).join()}`)
    this.#ended.set(call.id, how)
  }
}
/** The lines of the page's list of calls: how each goes, and what it says of itself. */
export const linesOf = (page: ShownPage): string[] => page.all('.started-call').map((line) =>
  `${line.querySelector('.pill')?.textContent}: ${line.querySelector('b')?.textContent}`)
