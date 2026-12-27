// The console's server as far as the names of profiles go (`toft.console.screens.names`), for the pages
// that load them, offer them and forget them.
import type { ProfileTable } from '../src/editor/names'
import type { ProfileNames } from '../src/screens/queries/shapes'
import { REAL } from './answers'
import { type Answers, type Asked, refused } from './page'

export const READ_AT = '2026-12-22T09:58:00+00:00'
const table = (number: number, name: string, more: Partial<ProfileTable> = {}): ProfileTable => ({ number, schema: 'main', own: true, name, type: 'table', columns: null, ...more })
export const TABLES = [table(1, 'orders'), table(2, 'customers'), table(3, 'open_orders', { type: 'view' })]
const COLUMNS: [string, string][] = [['id', 'INTEGER'], ['region', 'TEXT']]
type Body = Record<string, unknown>

export class NamesServer {
  /** What a load finds. */
  tables = TABLES
  kept = new Map<string, ProfileNames>()
  /** The loads and reads of columns that go on, by their id. */
  calls = new Map<string, Body>()
  /** What comes of the next ones: whether they end by themselves, and why they fail. */
  ends = true
  fails: { code: string; message: string; hint: string } | null = null
  /** Until when the yes to each production profile holds, null while it waits. */
  yeses = new Map<string, boolean>()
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
        [`POST ${names}/load`]: ({ body }: Asked) => this.#starts(name, body as Body, 'db.load_names', () => { this.keep(name) }, true),
        [`POST ${names}/columns`]: ({ body }: Asked) => {
          const { table: number } = body as { table: number }
          if (!this.kept.get(name)?.tables.some((one) => one.number === number)) return refused(409, 'NAMES_CHANGED', 'these names were loaded again meanwhile', 'Pick the table again.')
          return this.#starts(name, body as Body, 'db.load_columns', () => { this.#fill(name, number) })
        },
        [`POST ${names}/forget`]: () => {
          const forgotten = this.kept.get(name)?.count ?? 0
          this.kept.delete(name)
          return { forgotten }
        },
      })
    }
  }
  look(name: string, mark?: string): ProfileNames {
    const now = this.kept.get(name) ?? REAL.names.none as ProfileNames
    const same = !!mark && mark.split('.')[0] === now.mark?.split('.')[0]
    return same ? { ...now, whole: false, tables: mark === now.mark ? [] : now.tables.filter(({ columns }) => columns) } : now
  }
  /** The tenant keeps what a load finds now. */
  keep(name: string, more: Partial<ProfileNames> = {}): void {
    this.kept.set(name, { state: 'kept', count: this.tables.length, loaded_at: READ_AT, more: false, mark: `${this.#begun += 1}.0`, whole: true, tables: this.tables, loading: null, ...more })
  }
  /** End the calls that go on, as `more` says. */
  end(more: Body = {}): void {
    for (const [id, call] of this.calls) {
      const { does, ...said } = call as Body & { does?: () => void }
      if (!said.ended) {
        if (!more.status) does?.()
        this.calls.set(id, { ...said, ended: true, status: 'success', ...more })
      }
    }
    for (const [name, now] of this.kept) this.kept.set(name, { ...now, loading: null })
  }
  #fill(name: string, number: number): void {
    const now = this.kept.get(name)
    if (now) this.kept.set(name, { ...now, mark: `${now.mark?.split('.')[0]}.${this.#filled += 1}`, tables: now.tables.map((one) => (one.number === number ? { ...one, columns: COLUMNS } : one)) })
  }
  #starts(name: string, { yes, said }: Body, operation: string, does: () => void, all = false): unknown {
    let held: object | null = null
    if (this.production.has(name)) {
      if (said && this.yeses.has(yes as string)) this.yeses.set(yes as string, true)
      const id = this.yeses.has(yes as string) ? yes as string : `N${this.yeses.size + 1}`
      if (!this.yeses.get(id)) {
        this.yeses.set(id, false)
        return { problems: [], asks: [`This reads production: \`${name}\` is a profile of prod.`], started: null, days: null, yes: { id, left_s: null, holds_s: 1800 } }
      }
      held = { id, left_s: 1800, holds_s: 1800 }
    }
    const id = `S${this.calls.size + 1}`
    this.calls.set(id, { ...REAL.names.done, operation, run_id: `RUN${id}`, ended: false, status: 'running', report: null, does })
    this.answers[`${this.at}/started/${id}`] = () => this.calls.get(id) // JSON leaves `does` out
    if (this.fails) this.end({ status: 'failed', errors: [{ ...this.fails, field: null }], report: null })
    else if (this.ends) this.end()
    else if (all) this.kept.set(name, { ...this.look(name), loading: id })
    return { problems: [], asks: [], started: id, days: null, yes: held }
  }
}
