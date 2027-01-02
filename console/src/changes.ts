// The changes a page makes: each a run of its own, with a notice whose Undo takes back that change
// alone (the `undo` of the module that made it), and one at a time.
import { onBeforeUnmount, ref, shallowReactive, shallowRef } from 'vue'
import { type Failure, inLevel, post, warningsIn } from './api'
import { changes } from './moment'
import { attempt, awayFrom, changed, type Notice, partly, tell, tellNotDone } from './notices'
import { visible } from './text'
import { takenBack, type Told } from './undos'

/** What a change says besides its own: which runs it made (`Told`), or which operation it took back
 * itself. */
interface Changed extends Told {
  undone?: string
  /** Of a change to many: how many it left as they are. Its warnings say why. */
  left?: number
}
/** `answer` without the warnings that the reader was shown before it was made. */
export const butFor = <Answer>(known: readonly string[], answer: Answer): Answer =>
  (known.length ? { ...answer, warnings: warningsIn(answer).filter(({ code }) => !known.includes(code)) } : answer)
/** What a notice adds when another page or a terminal changed the same meanwhile, so that what was typed over it
 * is no surprise: ` It was changed meanwhile: it was “sales”.` `began` is what it showed as its reader began. */
export const meanwhile = (was: string, began: string | undefined, says: string): string =>
  (began === undefined || visible(was) === visible(began) ? '' : ` It was changed meanwhile: ${says}.`)
/** What was done, in words: said before the answer comes, or made of it, with what its reader may want next. */
type Says = string | { text: string; hint?: string; act?: Notice['act'] }
type Said<Answer> = string | ((answer: Answer) => Says)
type Body = object | (() => Promise<object>)
type Asked<Answer> = [path: readonly string[], body: Body, what: Said<Answer>, refused?: (failure: Failure) => void, known?: readonly string[]]
export type Change = ReturnType<typeof useChanges>['change']
/** What a list needs whose rows each have a change of their own. */
export type Changes = Pick<ReturnType<typeof useChanges>, 'change' | 'changeOf' | 'inTurn' | 'makingOf'>

const REST = 400 // ms: the second of two quick presses may come after the first was answered
const MAKING = 'A change of it is being made'

/** One change at a time: a press while another is made, or right after it, does nothing (`making`
 * says why). It would only find that it is so already, and take the place of the first one's Undo.
 * `rests`: whether there is that moment after what came of the work. After a refusal that shows at its field
 * nothing was changed, and its reader has something to press next.
 *
 * A page whose list has a button in each row takes `aloneOf` and `makingOf` for those. Whatever it is that
 * was pressed, it is made after what was pressed before (`inTurn`). */
export function useOneAtATime() {
  const making = ref<string | null>(null)
  const inTurn = useInTurn()
  let rest: number | undefined
  onBeforeUnmount(() => clearTimeout(rest))
  async function alone<T>(work: () => Promise<T>, rests: (came: T) => boolean = () => true): Promise<T | undefined> {
    if (making.value) return undefined
    making.value = MAKING
    let wait = REST
    try {
      const came = await inTurn(work)
      if (!rests(came)) wait = 0
      return came
    } finally {
      if (wait) rest = window.setTimeout(() => { making.value = null }, wait)
      else making.value = null
    }
  }

  const going = shallowReactive(new Set<string>()) // the things of which a change is being made, or just was
  /** The same for `one` of several, as a row is: a second press on it does nothing, and one on another is
   * another change, which waits for this one. */
  async function aloneOf<T>(one: string, work: () => Promise<T>): Promise<T | undefined> {
    if (going.has(one)) return undefined
    changes()
    going.add(one)
    try {
      return await inTurn(work)
    } finally {
      window.setTimeout(() => { going.delete(one) }, REST)
    }
  }
  /** Why `one` takes no change now. */
  const makingOf = (one: string): string | null => (going.has(one) ? MAKING : making.value)
  return { alone, aloneOf, inTurn, making, makingOf }
}

/** What is done one after the other, in the order it was asked for, whatever became of the one before. */
export function useInTurn() {
  let last: Promise<unknown> | null = null // null: nothing is being done
  return function inTurn<T>(work: () => Promise<T>): Promise<T> {
    const mine = last ? last.then(work) : work()
    const over = mine.catch(() => undefined).then(() => { if (last === over) last = null })
    last = over
    return mine
  }
}

/** What a form of `level` says of a change of it that was `refused`: beside its fields while it is on the
 * page. Once it was left, a notice says it (`tellNotDone`). */
export function useRefused(level: () => string) {
  const its = level()
  const refused = shallowRef<Failure | null>(null)
  let left = false
  onBeforeUnmount(() => { left = true })
  function refuse(failure: Failure, what: string, done: string, not?: string): void {
    if (left) tellNotDone(its, failure, what, done, { not })
    else refused.value = failure
  }
  return { refused, refuse }
}

/** The notice of a line that was refused in `level`: it says which, as its reader may be on another page by then
 * (`unsent.ts` has it there again for them). */
export const notAdded = (level: string, line: string) => (failure: Failure): void =>
  tellNotDone(level, failure, `“${visible(line)}”`, 'added')

/** Changes made in `level`, after each of which `then` shows what there is now. */
export function useChanges(level: () => string, then: () => Promise<unknown>) {
  const { alone, aloneOf, inTurn: queued, making, makingOf } = useOneAtATime()

  /** Do one: true when it was done. `what` says what was done, and by which operation; `refused`
   * shows why not in place of a notice. A `body` that has to be made first can do something before
   * it, and when that fails nothing is changed. `known`: warnings that were shown already. */
  const change = async <Answer extends object>(...asked: Asked<Answer>): Promise<boolean> => await alone(ready(asked)) ?? false

  /** The same for `one` of several, as a row is (`aloneOf`): two presses on two are two changes. */
  const changeOf = async <Answer extends object>(one: string, ...asked: Asked<Answer>): Promise<boolean> =>
    await aloneOf(one, ready(asked)) ?? false

  /** The same after the one that is being made, and never instead of it: for what nobody does
   * twice by a slip of the hand, such as a text they typed or a card they moved. */
  const inTurn = <Answer extends object>(...asked: Asked<Answer>): Promise<boolean> => queued(ready(asked))

  function ready<Answer extends object>(asked: Asked<Answer>): () => Promise<boolean> {
    const there = level() // where it was made, wherever the reader is by the time of an undo
    return () => make(there, ...asked)
  }
  async function make<Answer extends object>(there: string, ...[path, body, what, refused, known = []]: Asked<Answer>): Promise<boolean> {
    let said = ''
    let more: Exclude<Says, string> | undefined
    let told: Changed = {}
    const done = await attempt(async () => {
      const answer = await post<Answer & Changed>(inLevel(there, ...path), typeof body === 'function' ? await body() : body)
      told = answer
      const says = typeof what === 'string' ? what : what(answer)
      if (typeof says !== 'string') more = says
      said = typeof says === 'string' ? says : says.text
      return butFor(known, answer)
    }, refused)
    if (done) {
      // what there is now shows also when it was not undone: something else changed it since
      const undo = told.runs_made?.length ? takenBack(there, told, then) : undefined
      if (told.left) partly(there, said, [], undo)
      else if (undo) changed(said, undo, more)
      else if (told.undone) tell(said, { on: awayFrom(there, 'a change was taken back.') })
      else tell('Nothing changed: it was so already.')
    }
    await then()
    return done
  }
  return { change, changeOf, inTurn, making, makingOf }
}
