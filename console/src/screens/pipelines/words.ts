// How the pages of the pipelines say what a run did: of a pipeline in the list, of a run, and of
// each of its steps. Of rules and rows it says how many, as run history does.
import type { Issue } from '../../api'
import { breaksRule } from '../../brokenrows'
import { statusLabel } from '../../status'
import { startedAt } from '../../time'
import { many, number } from '../lakes/words'
import type { Answer, Inputs, LastRun, Line, NotKnown, Run, Step, Verdict, Went, Wrote } from './shapes'

export const NEVER = 'never'
export const isRunning = ({ status }: { status: string }): boolean => status === 'running'
/** Whether it was stopped, by a person or because its process went away. */
export const isStopped = ({ status }: { status: string }): boolean => status === 'cancelled' || status === 'interrupted'

/** `0.4 s`, `12 s`, `1 min 20 s`, `2 h 5 min`. */
export function seconds(of: number): string {
  if (of < 9.95) return `${of.toFixed(1)} s`
  const whole = Math.round(of)
  if (whole < 60) return `${whole} s`
  const min = Math.floor(whole / 60)
  return min < 60 ? `${min} min ${whole % 60} s` : `${Math.floor(min / 60)} h ${min % 60} min`
}
/** Run history's `140ms`, `1.46s`, `1m03s` or `2h05m`, in the words of these pages. */
function inWords(duration: string): string {
  const [, h, min, s, ms] = /^(?=\d)(?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?(?:(\d+)ms)?$/.exec(duration) ?? []
  const all = Number(h ?? 0) * 3600 + Number(min ?? 0) * 60 + Number(s ?? 0) + Number(ms ?? 0) / 1000
  return h ?? min ?? s ?? ms ? seconds(all) : duration
}
/** How long a run took; '' while that is not known. Of one that is not in the run index, history says it. */
export function tookOf({ started_at: from, finished_at: to, duration }: Pick<Run, 'started_at' | 'finished_at' | 'duration'>): string {
  const took = to ? (Date.parse(to) - Date.parse(from)) / 1000 : NaN
  return Number.isNaN(took) ? inWords(duration ?? '') : seconds(Math.max(0, took))
}
export const versionOf = ({ table, version }: Wrote): string => `${table} version ${number(version)}`
const listed = (names: readonly string[]) =>
  (names.length < 3 ? names.join(' and ') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`)

// -- the list -------------------------------------------------------------------------------------

/** What a line of the list is counted as: how its last run went, or that it has none. */
export const groupOf = ({ last }: Pick<Line, 'last'>): string => (last ? (isStopped(last) ? 'stopped' : last.status) : NEVER)
const ORDER = ['failed', 'running'] // what needs a look, then what goes on: the rest keeps its order
/** The lines as the list has them: the level's own before Personal's, and of each first what needs a look. */
export function inOrder(lines: readonly Line[]): Line[] {
  const place = (line: Line) => {
    const at = ORDER.indexOf(groupOf(line))
    return [line.name.startsWith('personal:') ? 1 : 0, line.last ? (at < 0 ? ORDER.length : at) : ORDER.length + 1] as const
  }
  return [...lines].sort((a, b) => place(a)[0] - place(b)[0] || place(a)[1] - place(b)[1])
}
const warnedOf = ({ warned }: LastRun): string => {
  const rules = warned.reduce((sum, one) => sum + one.rules, 0)
  const [first] = warned
  return first ? `${many(rules, 'warning')} in ${warned.length === 1 ? `step ${first.step}` : many(warned.length, 'step')}` : ''
}
const WHY: Record<string, string> = { failed: 'broke', running: 'quiet' }
/** Where a run failed: in a step, or, as its process went away, after some. */
export const whereOf = ({ failed, done }: Pick<LastRun, 'failed' | 'done'>): string =>
  (failed ? `in step ${failed}` : done ? `after ${many(done, 'step')}` : 'before its first step ended')
/** What is to say under how the last run went, and how it looks: `in step X: 1 rule broken`. */
export function noteOf({ last, rev, steps, problem }: Line): { text: string; look: string } {
  if (problem) return { text: 'its document can’t be run by this toft', look: 'broke' }
  if (!last) return { text: 'try a dry run first', look: 'quiet' }
  const look = WHY[last.status] ?? 'warned'
  const now = last.done + 1
  // an earlier revision may have another number of steps than the latest, which the line is of
  if (isRunning(last)) return { text: last.rev !== rev ? `step ${number(now)}` : steps ? `step ${number(Math.min(now, steps))} of ${number(steps)}` : '', look }
  if (last.status === 'failed') return { text: `${whereOf(last)}: ${whyOf(last)}`, look }
  return { text: warnedOf(last), look }
}
const whyOf = ({ broken, error }: LastRun): string => (broken ? `${many(broken, 'rule')} broken` : error?.code ?? 'it failed')

/** The lines whose inputs are newer than what their last good run read. */
export const NEWER = 'newer'
/** Whether the list has `line` under the chip of `group`. */
export const isIn = (group: string, line: Line): boolean => (group === NEWER ? line.inputs.state === NEWER : groupOf(line) === group)
const OTHER_REVISION = 'other_revision'
const STATES: Record<string, string> = {
  in_personal: 'Shown in Personal', never_ran: 'Never ran', no_good_run: 'No run ended well', none_newer: 'No input is newer',
}
const NOT_KNOWN: Record<string, (name: string) => string> = {
  table: (name) => `table ${name}, which can’t be read`, not_kept: (name) => `what the last run read of ${name}`,
  database: (name) => `database ${name}`, address: (name) => `address ${name}`, files: (name) => `files in ${name}`, lookup: (name) => `lookup ${name}`,
  contract: (name) => `the contract of ${name}, which can’t be tested`,
  step: (name) => `step ${name}, which this toft can’t read`, steps: () => 'its steps can’t be read',
}
const notKnown = ({ kind, name }: NotKnown): string => (NOT_KNOWN[kind] ?? ((of: string) => `step ${of}`))(name)
/** `09:02` for one of today. */
const timeOf = (at: string | null, now: Date): string => (at ? startedAt(at, now).replace(/^(\d\d:\d\d):\d\d$/, '$1') : 'at a time not known')
const SOME = 3
const few = (all: readonly string[]): string => [...all.slice(0, SOME), ...(all.length > SOME ? [`and ${number(all.length - SOME)} more`] : [])].join('; ')
/** What the list says of a pipeline's inputs, a line for each thing, as `toft pipeline list` does
 * (`in_words` of the pipeline plugin's `inputs.py`): `tests/inputs.json` holds both to the same words.
 * What is not known is said beside what is newer; no line says that a pipeline is up to date. */
export function inputsOf({ state, last_good_rev, newer, not_known, after }: Inputs, now = new Date()): { text: string; look: string }[] {
  const other = state === OTHER_REVISION
  const said = [
    { text: other ? `Its last good run was of revision ${last_good_rev}` : STATES[state] ?? '', look: other ? 'warned' : 'quiet' },
    { text: newer.length ? `Inputs newer: ${few(newer.map(({ table, at }) => `${table}, ${timeOf(at, now)}`))}` : '', look: 'warned' },
    { text: after.length ? `Run first: ${few(after)}` : '', look: 'warned' },
    { text: not_known.length ? `Not known: ${few(not_known.map(notKnown))}` : '', look: 'quiet' },
  ].filter(({ text }) => text)
  return said.length ? said : [{ text: 'Not known', look: 'quiet' }]
}
/** Which of `lines` have no newer input that toft knows of, and may need a run all the same: a
 * list of those with newer inputs is no word on them. */
export function besidesNewer(lines: readonly Line[]): string {
  const rest = lines.filter((line) => !isIn(NEWER, line)).map(({ inputs }) => inputs)
  const said = [
    [rest.filter(({ not_known }) => not_known.length).length, 'with an input that is not known'],
    [rest.filter(({ state }) => state === 'never_ran' || state === 'no_good_run').length, 'that never ran well'],
    [rest.filter(({ state }) => state === OTHER_REVISION).length, 'whose last good run was of another revision'],
    [rest.filter(({ state }) => state === 'after').length, 'after another one that has to run'],
  ] as const
  const some = said.filter(([count]) => count).map(([count, what]) => `${number(count)} ${what}`)
  return some.length ? `Not among these: ${listed(some)}.` : ''
}

// -- a step of a run --------------------------------------------------------------------------------

/** `running`: this step is at work; `waiting`: nothing is known of it; `cut`: it had the first rows alone. */
export type State = 'waiting' | 'running' | 'done' | 'warned' | 'cut' | 'failed' | 'skipped'
/** A step as the run that is shown left it: what stands on its box, and what the table says it found. */
export interface Shown { state: State; says: string; more: string; found: string }

const warnings = ({ findings }: Went) => findings.filter(({ level }) => level !== 'error').length
const errors = ({ findings }: Went) => findings.length - warnings({ findings } as Went)
function shownOf(step: Step, went: Went, run: Run): Shown {
  const took = went.seconds === null ? '' : seconds(went.seconds)
  if (went.error) {
    const rules = errors(went)
    return { state: 'failed', says: 'failed', more: took, found: rules ? `${many(rules, 'rule')} broken` : went.error.code }
  }
  const cut = went.first_rows !== null
  const rows = went.rows === null ? step.makes ?? '' : `${cut && !step.inputs.length ? 'first ' : ''}${many(went.rows, 'row')}`
  const warned = warnings(went)
  const made = run.writes?.find((one) => one.step === step.id)
  const wrote = step.writes ? (run.dry_run ? 'nothing written' : made ? versionOf(made) : '') : ''
  return {
    state: warned ? 'warned' : cut ? 'cut' : 'done', says: rows, more: warned ? many(warned, 'warning') : took,
    found: [warned ? `${many(warned, 'rule')} broken, only a warning` : '', wrote].filter(Boolean).join('; '),
  }
}
/** The place of the step that was at work when a run was stopped, or its process went away; -1 of
 * one that ended by itself. It is the one after the last that ended, or the last when that could
 * still tell of an error. */
function cutOffAt({ status, steps, refused }: Run): number {
  const failed = steps?.findIndex(({ error }) => error) ?? -1
  if (!steps || !(isStopped({ status }) || (status === 'failed' && !refused && failed < 0))) return -1
  return failed < 0 ? steps.length : failed
}
/** Each step as `run` left it, by its id. Without a run, or of one whose steps nobody kept, what
 * each is made of stands there; `failed` is all that history says of such a one. */
export function stepsOf(steps: readonly Step[], run: Run | null, failed: string | null = null): Map<string, Shown> {
  const went = new Map(run?.steps?.map((one) => [one.id, one]))
  const at = run?.steps?.length ?? 0
  const cutOff = run ? cutOffAt(run) : -1
  return new Map(steps.map((step, place): [string, Shown] => {
    const names = step.makes ?? step.reads ?? step.writes ?? step.query ?? ''
    const own = went.get(step.id)
    if (run && own && !(own.error && isStopped(run))) return [step.id, shownOf(step, own, run)]
    if (step.id === failed && cutOff < 0) return [step.id, { state: 'failed', says: 'failed', more: '', found: '' }]
    if (!run?.steps) return [step.id, { state: 'waiting', says: names, more: '', found: '' }]
    if (place === cutOff) {
      // of one that failed with no step done nobody knows whether the first had begun
      return [step.id, { state: 'skipped', more: own?.seconds == null ? '' : seconds(own.seconds), ...(at || isStopped(run) ? { says: 'stopped', found: 'stopped in it' } : { says: 'did not end', found: 'did not end' }) }]
    }
    if (!isRunning(run)) return [step.id, { state: 'skipped', says: 'did not run', more: '', found: 'did not run' }]
    // a dry run says nothing of its steps until it ends
    return [step.id, place === at && !run.dry_run ? { state: 'running', says: 'running', more: '', found: '' } : { state: 'waiting', says: names, more: '', found: '' }]
  }))
}

// -- a run ------------------------------------------------------------------------------------------

export interface Told {
  status: string
  head: string
  text: string
  wrote: Wrote[]
  /** What stands before what it wrote. */
  wroteSaid: string
  errors: Issue[]
  warnings: Issue[]
  /** Rows broke a rule, and nobody has them any more. */
  rowsLost: boolean
}
/** The rules that rows broke in a run this page started, which has some of those rows. */
export const brokenIn = (answer: Pick<Answer, 'verdicts'> | null): Verdict[] => (answer?.verdicts ?? []).filter(({ passed, sample }) => !passed && sample.rows.length)
/** What only the run's own answer or history knows of it; `rows`: the page has those that broke a rule. */
export interface Besides { errors: Issue[]; warnings: Issue[]; failed: string | null; rows: boolean; usual?: string }

const FIRST_ROWS = 'reads the first rows of each source, and writes nothing'
/** How a run went, as its card says it; `run` is null when the revision that is shown never ran. */
export function toldOf(run: Run | null, { steps, rev, level }: { steps: readonly Step[]; rev: number; level: string }, known: Besides): Told {
  const told: Told = { status: run?.status ?? NEVER, head: '', text: '', wrote: [], wroteSaid: '', errors: known.errors, warnings: known.warnings, rowsLost: !!run && !isRunning(run) && !known.rows && brokeRows(run, known) }
  if (!run) return { ...told, head: rev ? `Rev ${rev} has not run in ${level}.` : `It has never run in ${level}.`, text: `Start with a dry run: it ${FIRST_ROWS}. The diagram is drawn from the saved document.` }
  const dry = run.dry_run
  const done = run.steps?.length ?? 0
  if (isRunning(run)) {
    const now = steps[done]
    return dry
      ? { ...told, head: `The dry run is going. ${known.usual ?? ''}`.trim(), text: `It ${FIRST_ROWS}. What each step did shows once it ends.` }
      : { ...told, head: `Running since ${startedAt(run.started_at)}. ${known.usual ?? ''}`.trim(), text: now ? `Step ${done + 1} of ${steps.length}: ${now.id}.` : '', wrote: run.writes ?? [], wroteSaid: 'Written so far:' }
  }
  const took = tookOf(run)
  const when = `${dry ? 'Dry run of' : 'Started'} ${startedAt(run.started_at)}${took ? `, took ${took}` : ''}.`
  const wrote = dry ? [] : run.writes ?? []
  const at = steps[cutOffAt(run)]
  const wroteNone = (): string => {
    if (dry) return ' Nothing was written.'
    if (dry === null) return ' Whether it was a dry run, which writes nothing, is not known here.'
    if (!run.writes) return ' What it wrote is not known here.'
    // one that is made as the process goes away is in the history of its table alone
    if (at?.writes && !run.writes.some(({ step }) => step === at.id)) return ` Whether ${run.status === 'failed' ? 'that step' : `step ${at.id}`} wrote ${at.writes} is not known here: the table’s own history says it.`
    return run.writes.length ? '' : ' Nothing was written.'
  }
  if (run.status === 'failed') {
    const failed = known.failed ?? run.steps?.find((one) => one.error)?.id
    return {
      ...told, head: failed ? `Step ${failed} failed.` : endOf(run, at), text: `${when}${wroteNone()}`,
      wrote, wroteSaid: 'Already written, and kept:',
    }
  }
  if (isStopped(run)) {
    const head = run.status === 'cancelled' ? 'It was cancelled.' : 'It was cut off: the process it ran in went away.'
    return { ...told, head, text: `${when}${wroteNone()}`, wrote, wroteSaid: 'Already written, and kept:' }
  }
  if (dry) return { ...told, status: 'dry_run', head: 'Every step ran, and nothing was written.', text: when }
  return { ...told, head: run.steps && run.status === 'success' ? 'Every step ended well.' : `It ended: ${statusLabel(run.status)}.`, text: run.writes ? when : `${when}${wroteNone()}`, wrote, wroteSaid: 'Wrote' }
}
/** Whether rows broke a rule in it: a rule that could not run says of none. */
const brokeRows = ({ steps }: Run, { errors: failed, warnings }: Besides): boolean =>
  steps?.some(({ findings }) => findings.some(({ violations }) => violations)) ?? [...failed, ...warnings].some(breaksRule)
/** Where a run failed that no step tells of; `at`: the step that was at work. */
function endOf(run: Run, at: Step | undefined): string {
  if (run.refused) return 'It was refused before it began.'
  if (!run.steps) return 'It failed.'
  if (!run.steps.length) return 'It failed before its first step ended.'
  return at ? `It failed while step ${at.id} ran.` : 'It failed after its last step.'
}
/** What the rules of level warn that rows broke say of a run whose own warnings nobody kept. */
export const warningsOf = ({ steps }: Pick<Run, 'steps'>): Issue[] => (steps ?? []).flatMap((step) => {
  const broken = step.findings.filter(({ level }) => level !== 'error')
  const rules = broken.map(({ rule, type, violations }) => `rule ${rule} (${type})${violations === null ? '' : `: ${many(violations, 'violation')}`}`)
  return broken.length ? [{ code: step.op === 'write' ? 'CONTRACT_WARNING' : 'CHECK_WARNING', message: `step ${step.id} (${step.op}): ${listed(rules)}`, hint: 'A rule of level warn stops nothing: the rows went on.' }] : []
})
/** What came of a run, for a line of the list of runs. */
export function resultOf(run: Run): { text: string; failed: boolean } {
  if (isRunning(run)) return { text: 'not known yet', failed: false }
  const failed = run.steps?.find((one) => one.error)?.id
  const versions = (run.writes ?? []).map(versionOf)
  const wrote = run.dry_run || run.writes ? (versions.length ? `wrote ${listed(versions)}` : '')
    : run.dry_run === null ? 'whether it was a dry run is not known here' : 'what it wrote is not known here'
  if (run.status !== 'failed') return { text: wrote || 'nothing written', failed: false }
  const last = run.steps?.at(-1)?.id
  const where = run.refused ? 'refused before it began' : failed ? `failed in ${failed}` : !run.steps ? 'failed' : last ? `failed after ${last}` : 'failed before its first step ended'
  return { text: [where, wrote].filter(Boolean).join('; '), failed: true }
}
