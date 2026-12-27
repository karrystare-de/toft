// The console's server as far as the names of profiles go (`toft.console.screens.names`), for the pages
// that load them, offer them and forget them. What it answers is what the real one answered (`REAL.names`),
// with other names in it.
import type { ProfileTable } from '../src/editor/names'
import type { ProfileNames } from '../src/screens/queries/shapes'
import type { Started } from '../src/screens/search/form'
import { REAL } from './answers'
import { type Answers, type Asked, refused } from './page'

export const READ_AT = '2026-12-22T09:58:00+00:00'
const table = (number: number, name: string, more: Partial<ProfileTable> = {}): ProfileTable => ({ number, schema: 'main', own: true, name, type: 'table', columns: null, ...more })
export const TABLES = [table(1, 'orders'), table(2, 'customers'), table(3, 'open_orders', { type: 'view' })]
const COLUMNS: [string, string][] = [['id', 'INTEGER'], ['region', 'TEXT']]
/** A call that went on: of which profile it is, and what it does as it ends well. */
interface Call extends Partial<Started> { of: string; does: () => void }
interface Yes { yes?: string; said?: boolean }
const LOAD = 'db.load_names'

export class NamesServer {
  /** What a load finds. */
  tables = TABLES
  kept = new Map<string, ProfileNames>()
  /** The loads and reads of columns that go on, by their id. */
  calls = new Map<string, Call>()
  /** What comes of the next ones: whether they end by themselves, and why they fail. */
  ends = true
  fails: { code: string; message: string; hint: string } | null = null
  /** Whether a cancel ends its load at once; a real worker is given a while. */
  stops = true
  /** Each yes by its id: to which profile, and whether it was given. */
  yeses = new Map<string, { to: string; given: boolean }>()
  production = new Set<string>(['erp-prod', 'app-prod'])
  /** What it answers; once a page shows, that page's. */
  answers: Answers = {}
  readonly at: string
  #filled = 0
  #begun = 0

  constructor(at: string, ...profiles: string[]) {
    this.at = at
    for (const name of profiles) {
      const names = `${at}/names/${name}`
      Object.assign(this.answers, {
        [names]: ({ query: { mark } }: Asked) => this.look(name, mark),
        [`POST ${names}/load`]: ({ body }: Asked) => this.#starts(name, body as Yes, LOAD, () => { this.keep(name) }),
        [`POST ${names}/columns`]: ({ body }: Asked) => {
          const { table: number } = body as { table: number }
          const table = this.kept.get(name)?.tables.find((one) => one.number === number)
          const { code, message, hint } = REAL.names.changed.error
          if (!table) return refused(409, code, message, hint)
          if (table.columns) return { ...REAL.names.read, yes: this.#held(name, (body as Yes).yes) }
          return this.#starts(name, body as Yes, 'db.load_columns', () => { this.#fill(name, number) })
        },
        [`POST ${names}/forget`]: () => {
          const forgotten = this.kept.get(name)?.count ?? 0
          this.kept.delete(name)
          return { ...REAL.names.forgotten, forgotten, runs_made: [] }
        },
      })
    }
  }
  look(name: string, mark?: string): ProfileNames {
    const loading = [...this.calls].find(([, call]) => call.of === name && call.operation === LOAD && !call.ended)?.[0] ?? null
    const now = { ...this.kept.get(name) ?? REAL.names.none as ProfileNames, loading }
    const same = !!mark && mark.split('.')[0] === now.mark?.split('.')[0]
    return same ? { ...now, whole: false, tables: mark === now.mark ? [] : now.tables.filter(({ columns }) => columns) } : now
  }
  /** The tenant keeps what a load finds now. */
  keep(name: string, more: Partial<ProfileNames> = {}): void {
    this.kept.set(name, { state: 'kept', count: this.tables.length, loaded_at: READ_AT, more: false, left_out: 0, mark: `${this.#begun += 1}.0`, whole: true, tables: this.tables, loading: null, ...more })
  }
  /** Those that go on have read as many names by now. */
  reads(tables: number): void {
    for (const [id, call] of this.calls) if (!call.ended) this.calls.set(id, { ...call, report: { tables }, cut: {} })
  }
  /** What it says to `path` from now on is on its way until it is let go (`go`): what it was as it was asked.
   * `most`: that of so many, and the ones after them are answered at once. */
  holds(path: string, most = Infinity): { waits: () => number; go: () => void } {
    const real = this.answers[path] as (asked: Asked) => unknown
    let on: (() => void)[] = []
    this.answers[path] = async (asked: Asked) => {
      const said = JSON.parse(JSON.stringify(real(asked))) as unknown
      await new Promise<void>((over) => {
        on.push(over)
        if (on.length >= most) this.answers[path] = real
      })
      return said
    }
    return { waits: () => on.length, go: () => { for (const over of on) over(); on = []; this.answers[path] = real } }
  }
  /** End the calls that go on, or the one `only`: well, or as `how` says of those that did nothing. */
  end(how?: Partial<Started>, only?: string): void {
    for (const [id, call] of this.calls) {
      if (call.ended || (only && id !== only)) continue
      if (!how) call.does()
      this.calls.set(id, { ...call, ...(how ?? REAL.names.done), operation: call.operation, run_id: call.run_id })
    }
  }
  /** The profile points somewhere else now. */
  moved(name: string): void { this.keep(name, { state: 'elsewhere', mark: null, tables: [] }) }
  /** Those that go on were cancelled. */
  cancelled(): void { this.end(REAL.names.cancelled) }
  #fill(name: string, number: number): void {
    const now = this.kept.get(name)
    if (now) this.kept.set(name, { ...now, mark: `${now.mark?.split('.')[0]}.${this.#filled += 1}`, tables: now.tables.map((one) => (one.number === number ? { ...one, columns: COLUMNS } : one)) })
  }
  /** The yes `id`, if it is one to that profile and holds. */
  #held(to: string, id?: string): object | null {
    const its = this.yeses.get(id ?? '')
    return its?.given && its.to === to ? { id, left_s: 1800, holds_s: 1800 } : null
  }
  #starts(name: string, { yes, said }: Yes, operation: string, does: () => void): unknown {
    if (this.production.has(name)) {
      const had = this.yeses.get(yes ?? '')
      const its = yes && had?.to === name ? yes : `N${this.yeses.size + 1}`
      this.yeses.set(its, { to: name, given: its === yes && (!!had?.given || !!said) })
      if (!this.#held(name, its)) return { ...REAL.names.asks, asks: [`This reads production: \`${name}\` is a profile of prod.`], yes: { id: its, left_s: null, holds_s: 1800 } }
    }
    const running = operation === LOAD ? this.look(name).loading : null
    const id = running ?? `S${this.calls.size + 1}`
    if (!running) {
      this.calls.set(id, { operation, of: name, ended: false, run_id: `RUN${id}`, progress: null, can_cancel: false, warnings: [], does })
      this.answers[`${this.at}/started/${id}`] = () => ({ ...this.calls.get(id), of: undefined, does: undefined })
      this.answers[`POST ${this.at}/runs/RUN${id}/cancel`] = () => {
        if (this.stops) this.cancelled()
        return {}
      }
      if (this.fails) this.end({ ...REAL.names.cancelled, errors: [{ ...this.fails, field: null }] }, id)
      else if (this.ends) this.end(undefined, id)
    }
    return { ...REAL.names.begun, started: id, yes: this.#held(name, yes) }
  }
}
