// What a press of Ctrl+Z does (design, "Undo reaches back"): it takes back the newest change, as it was
// left, or nothing, and says which. A newer one that can't be taken back is said first; the press
// after that goes past it. One press is done after the other, and after what is being sent.
import { allSent, Failure, failureOf, inLevel, isSending, type Issue, post, warningsIn } from './api'
import { labelOf } from './levels'
import { failedFrom, NAMES_NOTHING, notice, type On, show, tell, wordsBy } from './notices'
import { closed, labs } from './screens/notebooks/frames'
import { follow } from './screens/search/started'
import { many } from './text'
import { areBack, asOfNow, type Change, changesFrom, doubt, inItsLevel, isAway, isChanged, nextAfter, nextOf, ofRun, type Run, sayOf } from './undos'

const LONGEST = 20_000 // ms that a press waits for a change that is being sent
const NAMED = 2 // of the changes that can't be taken back, when there are more

const capital = (text: string) => `${text.charAt(0).toUpperCase()}${text.slice(1)}`
const ended = (text: string) => `${text}${/[.!?…]$/.test(text) ? '' : '.'}`
const why = ({ message, hint }: Issue, ...more: string[]) =>
  [ended(capital(message)), hint, ...more].filter(Boolean).join(' ')
/** The same for a failure of a level, which may name what that holds. */
const notIn = ({ level }: Issue): On => (level ? failedFrom(level, 'nothing was undone.') : NAMES_NOTHING)
/** Say why nothing was undone. It stays until it is read. */
const refuse = (words: Says & { on?: On }): void => {
  toRead += 1
  show({ on: NAMES_NOTHING, ...words, failed: true })
}
type Says = { text: string; hint: string | null }
/** Words of each level, for one of a change in `level`: first those of a page of `here`. */
const saying = (level: string | null, here: string | null, say: (here: string | null) => Says): Says & { on: On } => (
  { ...say(here), on: wordsBy(level, say) })

// -- one after the other --------------------------------------------------------------------------

let line: Promise<void> = Promise.resolve()
let presses = 0 // that wait, or are being done
let toRead = 0 // how often something was said that the next press is to come after
/** Of two quick presses the second is for the change before: it waits for the first, and does nothing
 * when that one said something its reader could not know as they pressed. */
function inTurn(work: () => Promise<void>): Promise<void> {
  const before = toRead
  presses += 1
  sayUndoing()
  return (line = line.then(async () => {
    try {
      if (toRead === before) await work()
    } catch (error) {
      const failure = failureOf(error)
      refuse({ text: 'Nothing was undone', hint: why(failure), on: notIn(failure) })
    }
    presses -= 1
    if (presses && toRead === before) sayUndoing()
  }))
}
const sayUndoing = (): void => show({
  text: 'Undoing…', stays: true, on: NAMES_NOTHING, quiet: presses < 2,
  hint: presses < 2 ? null : `Ctrl+Z was pressed again: ${presses === 2 ? 'the change before it is next' : `${presses - 1} changes before it are next`}.`,
})

// -- one change -----------------------------------------------------------------------------------

const UNDONE = { code: 'CHANGE_UNDONE', message: 'it was undone already', hint: 'Look at it now.', over: true }
let told: number | undefined // when a notice said what the next press is for
type Begun = { started?: string } & Record<string, unknown>
/** Have the console take its runs back, the last one first; what it says of that. It is told what is
 * open in this page's JupyterLab, as cells that are not saved there are in no file: a notebook that
 * has some stays. One that goes is closed there. */
async function askFor({ level, runs, sure }: Change): Promise<Record<string, unknown>> {
  const [last = '', ...others] = runs.map(({ run_id }) => run_id).reverse()
  const path = level === null ? `/api/tenants/changes/${encodeURIComponent(last)}/undo` : inLevel(level, 'changes', last, 'undo')
  const lab = level === null ? undefined : labs.get(level)
  const said = await post<Begun>(path, {
    ...(others.length ? { with: others } : {}),
    ...(lab?.open.length ? { lab: { open: lab.open, unsaved: lab.unsaved } } : {}),
    ...(sure ? { sure } : {}),
  })
  if (level !== null && typeof said.notebook === 'string') closed(level, said.notebook)
  if (said.undone_before) throw new Failure(UNDONE)
  if (!said.started || level === null) return said
  const { errors, report } = await follow(level, said.started, ({ ended }) => ended) // it may take long
  isChanged()
  if (errors?.[0]) throw new Failure(errors[0])
  return report ?? {}
}

/** What an undo of many says of them (`artifacts.undo`, `docs.undo`): how many are back. Null of any other. */
function backAgain({ artifacts, documents, gone }: Record<string, unknown>): string | null {
  const back = artifacts ?? documents
  if (typeof back !== 'number' || typeof gone !== 'number') return null
  const are = `${many(back, documents === undefined ? 'artifact' : 'document')} ${back === 1 ? 'is as it was' : 'are as they were'}.`
  return gone ? `${are} ${many(gone, 'was', 'were')} removed for good since.` : are
}

const AGAIN = ['TYPED_SINCE', 'NOTEBOOK_OPEN'] // what would be lost was said: the next press is a yes to that
/** What the next press is for once `change` is over. On a run's page (`Undo`) others may have been
 * made after it that this page has not heard of. */
function nextIs(change: Change, press: string): string {
  const next = nextAfter(change)
  if (!next) return ''
  if (press === 'Undo') return 'Ctrl+Z takes back the last change.'
  return `${press} again takes back ${next === 'last' ? 'the last change' : 'the change before it'}.`
}

/** `press`: what its reader pressed, and presses again. */
async function takeBack(change: Change, press: 'Ctrl+Z' | 'Undo' = 'Ctrl+Z'): Promise<void> {
  const its = { ...change } // as it is before its runs are taken back
  told = undefined
  const words = (how: string, hint: string | null, away: string | null) => saying(change.level, change.level, (here) => ({
    text: `${how}${inItsLevel(its, here)}: ${sayOf(its, here)}`, hint: isAway(change, here) ? away : hint,
  }))
  let failure: Failure
  try {
    let warnings: Issue[] = []
    let isLate = false // it was taken back the last time, and only the answer was lost
    let are: string | null = null
    const more = await change.back(async () => {
      const said = await askFor(change).catch((error: unknown) => {
        isLate = !!change.asked && failureOf(error).code === UNDONE.code
        if (!isLate) throw error
        return {}
      })
      warnings = warningsIn(said)
      are = backAgain(said)
      return said
    })
    change.over = true
    change.asked = undefined
    areBack(its.runs)
    const besides = typeof more === 'string' ? more : are
    if (!isLate) return show({ ...words('Undone', besides, null), warnings })
    const next = nextIs(change, press)
    toRead += 1 // the next press is for another change
    told = asOfNow()
    return show({ ...words('Undone already', [besides, next].filter(Boolean).join(' '), next), stays: true })
  } catch (error) {
    failure = failureOf(error)
  }
  const how = failure.unsure || change.asked ? 'Maybe undone' : failure.code === UNDONE.code ? 'Undone already' : 'Not undone'
  change.over = failure.over && !failure.unsure
  change.waits = failure.code === 'EDITED_SINCE'
  change.sure = AGAIN.includes(failure.code)
  if (failure.unsure) doubt(change)
  else if (change.over) change.asked = undefined
  told = asOfNow()
  const again = `${press} again ${change.sure ? 'undoes it all the same' : 'tries it once more'}.`
  const next = !change.over && !change.waits ? again : nextIs(change, press)
  refuse(words(how, failure.code === UNDONE.code ? next : why(failure, next), [`A page of ${labelOf(change.level ?? '')} can show why.`, next].filter(Boolean).join(' ')))
}

// -- what is pressed ------------------------------------------------------------------------------

/** Take back what the notice tells of; `then` shows what there is after another change. */
export function undoNow(here: string | null, then: () => void): Promise<void> {
  const change = notice.value?.undo
  return change && !isSending() ? inTurn(() => takeBack(change)) : undoLast(here, then)
}

/** Take back the change of a run, from that run's page. */
export function undoRun(run: Run, about: string | null, then: () => unknown): Promise<void> {
  return inTurn(() => takeBack(ofRun(run, about), 'Undo').finally(then))
}

/** Take back the newest change that can be, wherever this page made it, or anyone in the level of the
 * page (`here`); `then` shows what there is once one is undone whose page does not. */
export function undoLast(here: string | null, then: () => void): Promise<void> {
  return inTurn(async () => {
    if (!await allSent(LONGEST)) return refuse({ text: 'Nothing was undone: a change is still being made.', hint: 'Press Ctrl+Z again once it is there.' })
    let changes: Change[]
    try {
      changes = await changesFrom(here)
    } catch (error) {
      const failure = failureOf(error)
      return refuse({ text: "Nothing was undone: toft can't tell now what was changed last.", hint: why(failure), on: notIn(failure) })
    }
    const { next, newer } = nextOf(changes)
    const other = told !== undefined && next && !next.own && next.at > told
    told = undefined
    if (newer.length || other) {
      for (const one of newer) one.told = true
      told = asOfNow()
      return refuse(saysNewer(newer, next, here))
    }
    if (next) return await takeBack(next).finally(next.text ? undefined : then)
    tell(here === null ? 'Nothing to undo' : `Nothing to undo in ${labelOf(here)}`, {
      on: NAMES_NOTHING, hint: 'Ctrl+Z takes back the last ten changes of an hour. A run that can still be undone has Undo on its page.',
    })
  })
}
/** That nothing was undone yet, as something newer is there, and what the next press is for. */
const saysNewer = (newer: readonly Change[], next: Change | undefined, at: string | null) => saying(null, at, (here) => {
  const begins = (one: Change) => (one.runs.length ? sayOf(one, here) : capital(sayOf(one, here))) // an operation is as it is written
  const said = (one: Change) => ended(begins(one)) + (isAway(one, here) ? ` It was${inItsLevel(one, here)}.` : '')
  const more = newer.length - NAMED
  const named = [...newer.slice(0, NAMED).map(said), more > 0 ? `And ${more} more.` : ''].filter(Boolean).join(' ')
  const what = newer.length === 1 ? 'the last change' : `the last ${newer.length} changes`
  return {
    text: newer.length ? `Nothing was undone: ${what} can't be. ${named}` : 'Nothing was undone: something newer was changed meanwhile.',
    hint: next ? `Ctrl+Z again ${next.asked ? 'tries once more' : 'takes back'}${inItsLevel(next, here)}: ${sayOf(next, here)}` : 'Nothing before that can be undone.',
  }
})

/** For a test: a page that starts anew has pressed nothing. */
export function forgetPresses(): void {
  line = Promise.resolve()
  presses = 0
  told = undefined
}
