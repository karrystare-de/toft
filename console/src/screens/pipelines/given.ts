// The form of a run: a field for each variable and bind of the pipeline, and how the values typed in
// it go with the call. A value that the reader leaves empty is the document's own.
import { visible } from '../../text'
import type { Field, Form, Problem } from '../search/form'
import type { Pipeline, Variable } from './shapes'
import { type Kind, kindOf, wordOf } from './typed'

const [ROWS, BIND] = ['rows', 'bind']

/** The variables, each once: a bind has one line for each value that the sources give it, and is
 * `required` when one of them gives none. */
function named({ variables }: Pipeline): { one: Variable; required: boolean; values: string[]; kind: Kind }[] {
  return [...new Set(variables.map(({ name }) => name))].map((name) => {
    const lines = variables.filter((line) => line.name === name)
    return { one: lines[0] as Variable, required: lines.some(({ required }) => required), values: lines.flatMap(({ value }) => value ?? []), kind: kindOf(lines) }
  })
}
/** The name of a variable's field: none of the form's own begins so, nor a param of the call (`name`,
 * `rev`, `dry_run`), nor what every object has (`__proto__`). The reader sees the variable's name. */
const fieldOf = (name: string) => `:${name}`

const HOW: Record<Kind, string> = {
  text: 'Text, as you type it.', number: '', yes: '', list: 'A list: [1, 2].',
  any: 'Typed as in the command line: 12, 2.5 and true are those, 2026-12-20 and 2.50 are texts, and so is "12". @yesterday and the other date words are days.',
}
const DAY = 'A day, such as 2026-12-20, or a date word: @today, @yesterday, @today-7 (any number of days), @month (its first day) or @last-month.'
const DAYS = 'A list of days or date words: ["2026-12-20", "@yesterday"].'
const EACH_RUN = 'The document has no value for it, so each run gives one. '
const CUT = 'A slice of the pipeline cuts it; one given here is used instead. '
function helpOf({ kind: of, is_date: day }: Variable, required: boolean, values: string[], kind: Kind): string {
  const what = of === BIND ? 'A bind of its sources. ' : ''
  const has = values.length > 1 ? `The document gives it several values (${visible(values.slice(0, 3).join(', '))}); one given here is for all of them. ` : ''
  return `${what}${values.length ? has : required ? EACH_RUN : CUT}${day && kind === 'text' ? DAY : day && kind === 'list' ? DAYS : HOW[kind]}`.trim()
}
/** The fields of a run of `pipeline`; a dry one may say how many rows it reads. */
export function formOf(pipeline: Pipeline, dry: boolean, usage: string): Form {
  const base: Omit<Field, 'name' | 'flag' | 'help'> = {
    kind: 'text', required: false, default: null, choices: [], secret: false, confirm: false, asked: false, names: false, names_need: [], names_typed: false,
  }
  const fields = named(pipeline).map(({ one, required, values, kind }): Field => {
    const yes = kind === 'yes'
    return {
      ...base, name: fieldOf(one.name), label: dry && one.name === ROWS ? fieldOf(one.name) : one.name, flag: `--var ${one.name}=`, required, default: values.length === 1 ? values[0] ?? null : null,
      kind: yes ? 'choice' : 'text', choices: yes ? ['true', 'false'] : [], help: helpOf(one, required, values, kind),
    }
  })
  const rows: Field = { ...base, name: ROWS, flag: '--rows', help: 'How many rows to read of each source; the rest stays unread. Left empty: 1,000, or what `dry_run_rows` of the pipeline’s config says.' }
  return { name: 'pipeline.run', usage, help: '', about: '', in: 'either', dry_run: false, dated: true, tier: 'S1', does: 'keeps', changes_with: [], fields: dry ? [...fields, rows] : fields }
}
/** What is typed for each variable, in the words that the server reads back as that value. */
const wordsIn = (pipeline: Pipeline, typed: Record<string, unknown>) => named(pipeline).map(({ one, required, kind }) => {
  const value = typed[fieldOf(one.name)]
  return { one, required, said: typeof value === 'string' ? wordOf(kind, value) : null }
})
/** What is typed, as `pipeline.run` takes it. */
export function varsOf(pipeline: Pipeline, typed: Record<string, unknown>): { vars?: string[]; rows?: unknown } {
  const vars = wordsIn(pipeline, typed).flatMap(({ one, said }) => (said && 'word' in said ? [`${one.name}=${said.word}`] : []))
  return { ...(vars.length ? { vars } : {}), ...(typed[ROWS] ? { rows: typed[ROWS] } : {}) }
}
/** A problem that the server has with one of the values, at the field of its variable. */
export const placed = (problem: Problem): Problem => (problem.field === 'vars' && problem.key ? { ...problem, field: fieldOf(problem.key) } : problem)
/** What is wrong with it that the page alone can tell, as it knows what the document holds; `whole`: also what is missing. */
export const wrongIn = (pipeline: Pipeline, typed: Record<string, unknown>, whole = true): Problem[] => wordsIn(pipeline, typed).flatMap(({ one, required, said }): Problem[] => {
  const field = fieldOf(one.name)
  if (said) return 'word' in said ? [] : [{ field, ...said }]
  return whole && required ? [{ field, message: 'This is required', hint: 'The document has no value for it, so each run gives one' }] : []
})
