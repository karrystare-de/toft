// A run form: what `params.describe` says of an operation's params, and what is typed in it. The
// server holds the rules (`commands/NAME/start` says every problem on its field), so the page
// has none of its own but what only it can know: that a secret was typed twice alike.
import { Failure, type Issue, post } from '../../api'
import type { Broken } from '../../brokenrows'
import { humanSize } from '../../size'
import type { Told } from '../../undos'
import type { Days } from './days'

export interface Field {
  name: string
  /** What the reader sees for its name, of one that is no param of the operation. */
  label?: string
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
  /** The flags that stand in for it: while one is on, it neither shows nor goes with the call. */
  stood_in_by?: string[]
  names: boolean
  names_need: string[]
  names_typed: boolean
}
/** What an operation does to what is there, as the server says it of every one. */
export interface Does {
  /** Its safety tier: S0 reads, S1 changes things, S2 asks twice. */
  tier: string
  /** It only `reads`, `keeps` what is there, `changes` something (only with one of `changes_with`, if
   * there are any), or `loses` something and so asks first. */
  does: string
  /** The params that make one that reads without them change something, as the command line has them. */
  changes_with: string[]
}
/** The same in words, and how a list marks it: not at all, when it changes nothing. */
export function safetyOf({ tier, does, changes_with: asked }: Does): { mark: '' | 'changes' | 'twice'; said: string } {
  if (tier === 'S2') return { mark: 'twice', said: 'asks twice' }
  if (does === 'loses') return { mark: 'changes', said: 'asks first' }
  if (does === 'changes') return { mark: 'changes', said: asked.length ? `reads; ${asked.join(', ')} changes` : 'changes things' }
  return { mark: '', said: does === 'reads' ? 'reads' : 'keeps your data' }
}
/** Where a call runs, in a list and in a sentence: `either` when only the call itself says. */
export type Place = 'main' | 'runtime' | 'either'
export const PLACES: Record<Place, { in: string; said: string }> = {
  main: { in: 'main', said: 'runs in main' },
  runtime: { in: 'a runtime', said: 'a job in a runtime' },
  either: { in: 'main or a runtime', said: 'runs in main, or as a job in a runtime' },
}
export interface Form extends Does {
  name: string
  /** The command it is: `toft storage show SCOPE`. */
  usage: string
  help: string
  about: string
  in: Place
  dry_run: boolean
  /** Its values may be date words (`@yesterday`): what they are stands above Run (`days.ts`). */
  dated?: boolean
  fields: Field[]
}
/** A param to give again: why (in short, `badge`), and what is left of it. `marked`: what is left stands in its field,
 * with a mark where something was taken out. */
export interface Dropped { field: string; why: string; badge: string; left: string | null; marked: boolean }
/** The form of a call that is made again: what is kept of it, filled in. */
export interface Made extends Form {
  values: Record<string, Value>
  again: Dropped[]
  /** What is wrong with a value that it takes no longer. */
  wrong: Problem[]
  /** Params the operation has gained since: they have their default. */
  added: string[]
  /** When the preset it shows was saved: one that was saved again since is not run by it. */
  saved_at: string | null
}
/** Whether the call that was kept is a dry run: made again it is one too, until its form says no. */
export const isDry = (form: Form | Made | null): boolean => !!form && isMade(form) && form.values[DRY_RUN] === 'yes'
export const isMade = (form: Form | Made): form is Made => 'again' in form
/** `key`: the one value of the field that it is about, for a page that has a field for each. */
export interface Problem { field: string; message: string; hint: string | null; key?: string }
export interface Started extends Told {
  operation: string
  ended: boolean
  run_id: string | null
  /** Bytes copied, and of how many, while it copies something large. */
  progress?: { done: number; total: number } | null
  /** While it waits for a program in main, which a cancel ends. */
  can_cancel?: boolean
  status?: string
  /** What it answered; of a job that says how far it got, before it ended, its report so far. */
  report?: Record<string, unknown> | null
  /** How many rows a table of the report has, for one that was cut. */
  cut?: Record<string, number>
  /** The rules that rows break, each with some of those rows: nobody else has them. */
  broken?: Broken[]
  errors?: (Issue & { field: string | null })[]
  warnings: Issue[]
}
/** `days`: nothing was started, as its date words are other days by now than the page said. */
export interface Begun { problems: Problem[]; asks: string[]; started: string | null; days?: Days | null }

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

/** What was typed that is not what was kept, as the server takes it: a value it kept stays as it
 * is, one that was cleared (null) goes back to its default, and what is given again always goes. */
export function changes(form: Made, values: Values): Record<string, unknown> {
  const [now, was] = [given(form.fields, values), given(form.fields, { ...emptyValues(form.fields), ...form.values })]
  const all: Record<string, unknown> = {}
  for (const { name } of form.fields) {
    if (form.again.some(({ field }) => field === name)) {
      if (name in now) all[name] = now[name]
    } else if (JSON.stringify(now[name]) !== JSON.stringify(was[name])) all[name] = now[name] ?? null
  }
  return all
}

/** What was typed over what there `was`, as an operation that changes something takes it: what is as
 * it was is left out, and one that was emptied is given as nothing. */
export function edited(fields: readonly Field[], was: Values, values: Values): Record<string, unknown> {
  const [before, now] = [given(fields, was), given(fields, values)]
  const other = fields.filter(({ name }) => JSON.stringify(now[name]) !== JSON.stringify(before[name]))
  return Object.fromEntries(other.map((field) => [field.name, now[field.name] ?? nothing(field)]))
}

/** Bytes of a request that carries no document's text: the server's own limit (`Limits.body`). It cuts
 * off a larger one while it is sent, which a browser can't tell from a console that has stopped. */
const MOST = 1024 * 1024
/** Send what a form of `operation` holds; FORM_TOO_LARGE, before it is sent, for more than the server takes. */
export async function postForm<T>(operation: string, path: string, body: object): Promise<T> {
  if (new TextEncoder().encode(JSON.stringify(body)).length <= MOST) return post<T>(path, body)
  throw new Failure({
    code: 'FORM_TOO_LARGE', message: `the form holds more than the ${humanSize(MOST)} that a page may send, so nothing was sent`,
    hint: `Make the call in a notebook or a script: s.${operation}(...). Or put the data in a file, if the operation reads one.`,
  })
}

const HIDDEN = 'typed hidden'
/** What was given, to be read: of a secret only that it was. */
export const shownOf = (fields: readonly Field[], params: Record<string, unknown>): Record<string, unknown> =>
  Object.fromEntries(Object.entries(params).map(([name, value]) =>
    [name, fields.some((field) => field.name === name && field.secret) ? HIDDEN : value]))
/** What a call was asked for, as a question about it says it: `on` is the one value it was given,
 * when that says it all, else each param with its value. No secret. */
export function about(fields: readonly Field[], params: Record<string, unknown>): { on: string; all: Record<string, unknown> } {
  const all = shownOf(fields, params)
  const [only, ...others] = Object.values(all)
  const short = !others.length && typeof only === 'string' && only !== HIDDEN && only.length <= 80 && !only.includes('\n')
  return short ? { on: ` on ${only}`, all: {} } : { on: '', all }
}

/** What may be kept while the reader is elsewhere: nothing that is typed hidden, nor (`but`) what
 * run history does not keep either. */
export const keepable = (fields: readonly Field[], values: Values, but: readonly Dropped[] = []): Values =>
  Object.fromEntries(fields.filter(({ secret, name }) => !secret && !but.some(({ field }) => field === name))
    .map(({ name }) => [name, values[name] ?? '']))
