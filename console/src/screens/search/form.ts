// A run form: what `params.describe` says of an operation's params, and what is typed in it. The
// server holds the rules (`commands/NAME/start` says every problem on its field), so the page
// has none of its own but what only it can know: that a secret was typed twice alike.
import type { Issue } from '../../api'

export interface Field {
  name: string
  /** As the command line takes it: `--kind`, or `SCOPE` for a positional one. */
  flag: string
  kind: 'text' | 'choice' | 'flag' | 'list' | 'pairs'
  required: boolean
  /** The default as a person types it; null when leaving it out gives nothing. */
  default: string | null
  help: string
  choices: string[]
  secret: boolean
  /** Typed twice, as nothing shows it. */
  confirm: boolean
  /** What a terminal asks for: it shows with the required ones. */
  asked: boolean
  names: boolean
  names_need: string[]
  names_typed: boolean
}
export interface Form {
  name: string
  /** The command it is: `toft storage show SCOPE`. */
  usage: string
  help: string
  about: string
  tier: string
  /** What it does to what is there: `reads`, `keeps`, `changes` or `loses`. */
  does: string
  in: string
  dry_run: boolean
  fields: Field[]
}
export interface Problem { field: string; message: string; hint: string | null }
export interface Started {
  operation: string
  ended: boolean
  run_id: string | null
  status?: string
  report?: Record<string, unknown> | null
  /** How many rows a table of the report has, for one that was cut. */
  cut?: Record<string, number>
  errors?: (Issue & { field: string | null })[]
  warnings: Issue[]
}
export interface Begun { problems: Problem[]; asks: string[]; started: string | null }

export const DRY_RUN = 'dry_run'
/** What is typed in a field: a flag is `yes` or '', a list has a text for each value. */
export type Value = string | string[]
export type Values = Record<string, Value>

export const isMany = ({ kind }: Field): boolean => kind === 'list' || kind === 'pairs'
export const nothing = (field: Field): Value => (isMany(field) ? [''] : '')
export const emptyValues = (fields: readonly Field[]): Values =>
  Object.fromEntries(fields.map((field) => [field.name, nothing(field)]))

/** What was typed, as the server takes it: a field nobody touched is left out, so it has its
 * default. */
export function given(fields: readonly Field[], values: Values): Record<string, unknown> {
  const all: Record<string, unknown> = {}
  for (const field of fields) {
    const value = values[field.name] ?? ''
    if (Array.isArray(value)) {
      const some = value.filter((one) => one !== '')
      if (some.length) all[field.name] = some
    } else if (field.kind === 'flag') {
      if (value) all[field.name] = true
    } else if (value !== '') all[field.name] = value
  }
  return all
}

const HIDDEN = 'typed hidden'
/** What a call was asked for, as a question about it says it: `on` is the one value it was given,
 * when that says it all, else each param with its value. No secret. */
export function about(fields: readonly Field[], params: Record<string, unknown>): { on: string; all: Record<string, unknown> } {
  const all = Object.fromEntries(Object.entries(params).map(([name, value]) =>
    [name, fields.some((field) => field.name === name && field.secret) ? HIDDEN : value]))
  const [only, ...others] = Object.values(all)
  const short = !others.length && typeof only === 'string' && only !== HIDDEN && only.length <= 80 && !only.includes('\n')
  return short ? { on: ` on ${only}`, all: {} } : { on: '', all }
}

/** What may be kept while the reader is elsewhere: nothing that is typed hidden. */
export const keepable = (fields: readonly Field[], values: Values): Values =>
  Object.fromEntries(fields.filter(({ secret }) => !secret).map(({ name }) => [name, values[name] ?? '']))
