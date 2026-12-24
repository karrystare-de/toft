// The form of a run: a field for each variable and bind of the pipeline, and how the values typed in
// it go with the call. A value that the reader leaves empty is the document's own.
import { visible } from '../../text'
import type { Field, Form, Problem } from '../search/form'
import type { Pipeline, Variable } from './shapes'

const [ROWS, BIND] = ['rows', 'bind']
const EMPTY = ["''", '""'] // how an empty text is typed in a field: one left empty gives nothing
const isNumber = ({ value, is_text: text }: Variable) => !text && value !== null && /^-?\d/.test(value)

/** The variables, each once: a bind has one line for each value that the sources give it. */
function named({ variables }: Pipeline): { one: Variable; values: string[] }[] {
  const found = new Map<string, { one: Variable; values: string[] }>()
  for (const one of variables) {
    const known = found.get(one.name) ?? { one, values: [] }
    if (one.value !== null) known.values.push(one.value)
    found.set(one.name, known)
  }
  return [...found.values()]
}
/** The name of a variable's field: none of the form's own begins so, nor a param of the call (`name`,
 * `rev`, `dry_run`), nor what every object has (`__proto__`). The reader sees the variable's name. */
const fieldOf = (name: string) => `:${name}`

function helpOf(one: Variable, values: string[]): string {
  const what = one.kind === BIND ? 'A bind of its sources. ' : ''
  if (values.length > 1) return `${what}The document gives it several values (${visible(values.slice(0, 3).join(', '))}); one given here is for all of them.`
  if (one.required) return `${what}The document has no value for it, so each run gives one. A date is typed as 2026-12-20.`
  if (one.is_text) return `${what}Text, as you type it.`
  return one.kind === 'list' ? `${what}A list: [1, 2].` : what
}
/** The fields of a run of `pipeline`; a dry one may say how many rows it reads. */
export function formOf(pipeline: Pipeline, dry: boolean, usage: string): Form {
  const base: Omit<Field, 'name' | 'flag' | 'help'> = {
    kind: 'text', required: false, default: null, choices: [], secret: false, confirm: false, asked: false, names: false, names_need: [], names_typed: false,
  }
  const fields = named(pipeline).map(({ one, values }): Field => {
    const bool = !one.is_text && ['true', 'false'].includes(one.value ?? '')
    return {
      ...base, name: fieldOf(one.name), label: dry && one.name === ROWS ? fieldOf(one.name) : one.name, flag: `--var ${one.name}=`, required: one.required, default: values.length === 1 ? values[0] ?? null : null,
      kind: bool ? 'choice' : 'text', choices: bool ? ['true', 'false'] : [], help: helpOf(one, values),
    }
  })
  const rows: Field = { ...base, name: ROWS, flag: '--rows', help: 'How many rows to read of each source; the rest stays unread. Left empty: 1,000, or what `dry_run_rows` of the pipeline’s config says.' }
  return { name: 'pipeline.run', usage, help: '', about: '', in: 'either', dry_run: false, tier: 'S1', does: 'keeps', changes_with: [], fields: dry ? [...fields, rows] : fields }
}
/** What is typed, as `pipeline.run` takes it: text stays text, whatever it reads as. */
export function varsOf({ variables }: Pipeline, typed: Record<string, unknown>): { vars?: string[]; rows?: unknown } {
  const vars = [...new Map(variables.map((one) => [one.name, one])).values()].flatMap((one) => {
    const value = typed[fieldOf(one.name)]
    if (typeof value !== 'string') return []
    if (EMPTY.includes(value.trim())) return [`${one.name}=""`]
    return [`${one.name}=${one.is_text ? JSON.stringify(value) : value}`]
  })
  return { ...(vars.length ? { vars } : {}), ...(typed[ROWS] ? { rows: typed[ROWS] } : {}) }
}
/** What is wrong with it that the page can tell: the server says the rest. */
export const wrongIn = (pipeline: Pipeline, typed: Record<string, unknown>): Problem[] => named(pipeline).flatMap(({ one }): Problem[] => {
  const [field, value] = [fieldOf(one.name), typed[fieldOf(one.name)]]
  if (value === undefined) return one.required ? [{ field, message: 'This is required', hint: 'The document has no value for it, so each run gives one' }] : []
  if (isNumber(one) && typeof value === 'string' && !/^(-?\d[\d.eE+-]*|null)$/.test(value.trim())) {
    return [{ field, message: 'This is a number in the document', hint: 'Type a number, or null for no value' }]
  }
  return []
})
