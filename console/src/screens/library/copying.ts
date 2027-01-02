// The files on their way into a level's library, one after the other. They go on when their reader
// opens another page of the console; only the browser's own page has to stay, as it hands over the
// files that were dropped, picked or pasted.
import { shallowReactive, shallowRef } from 'vue'
import { Failure, failureOf, inLevel, type Issue, post } from '../../api'
import { askBeforeLosing } from '../../unsaved'
import { labelOf } from '../../levels'
import { KEPT, keptFor } from '../../forms'
import { awayFrom, changed, partly, tell, tellFailure, whyIn } from '../../notices'
import { many as counted } from '../../text'
import { takenBack, type Told, type Undo } from '../../undos'
import { follow, failureIn } from '../search/started'
import { sendFile, Stopped } from './sending'
import { type Added, briefly } from './shapes'

/** A file that is to be added: one the browser has, or one at a path of this computer. */
export interface Coming {
  name: string
  bytes: number
  title: string
  /** Whether that is only its name's: the server gives it a number when another has it by then. */
  own?: boolean
  /** Whether its reader knows that documents show another file by its title, and will show this. */
  takeOver?: boolean
  from: File | string
  move?: boolean
  /** Whether its reader said yes to its size. */
  confirm?: boolean
  /** Whether one of the library is missing this file, and gets it back: it keeps all it has. */
  back?: boolean
  /** The id of the one that is missing it, when nothing else may come of it: another file is
   * refused then. */
  of?: string
}
export interface Details { source?: string; tags?: string[] }
/** The one that is copied now. */
export interface Copying {
  file: Coming
  gone: number
  /** Stops it, when it is the browser that hands it over. */
  stop: (() => void) | null
}
/** What came of one: with none of these it was stopped, and nothing of it is kept. */
export interface Outcome { file: Coming; added?: Added & Told; failure?: Failure }

const LONG = 400 // ms: what is done sooner shows no card

/** The files of one level that wait, and the one on its way. */
export class Queue {
  readonly now = shallowRef<Copying | null>(null)
  readonly waiting = shallowRef<readonly Coming[]>([])
  /** Whether it takes so long that the page says how far it is. */
  readonly long = shallowRef(false)
  /** Those that were added last: a page shows them, and reads its list again when they change. */
  readonly last = shallowRef<readonly string[]>([])
  readonly level: string
  #working: Promise<unknown> = Promise.resolve()
  readonly #dropped = new Set<Coming>()

  constructor(level: string) {
    this.level = level
  }

  /** Whether a file of the browser's is among them. */
  get handing(): boolean {
    return [this.now.value?.file, ...this.waiting.value].some((one) => one && typeof one.from !== 'string')
  }

  /** Bring `files` in, once those before them are done, and give what came of each. */
  bring(files: readonly Coming[], details: Details = {}): Promise<Outcome[]> {
    this.waiting.value = [...this.waiting.value, ...files]
    const mine = this.#working.then(() => this.#work(files, details))
    this.#working = mine
    return mine
  }

  /** Stop those of `files` that are not there yet: nothing of them is kept. */
  stop(files: readonly Coming[]): void {
    const waits = files.filter((file) => this.waiting.value.includes(file))
    for (const file of waits) this.#dropped.add(file)
    this.waiting.value = this.waiting.value.filter((file) => !waits.includes(file))
    if (this.now.value && files.includes(this.now.value.file)) this.now.value.stop?.()
  }

  async #work(files: readonly Coming[], details: Details): Promise<Outcome[]> {
    const outcomes: Outcome[] = []
    const long = window.setTimeout(() => { this.long.value = true }, LONG)
    for (const file of files) {
      if (this.#dropped.delete(file)) {
        outcomes.push({ file })
        continue
      }
      this.waiting.value = this.waiting.value.filter((one) => one !== file)
      this.now.value = { file, gone: 0, stop: null }
      try {
        outcomes.push({ file, added: await this.#one(file, details) })
      } catch (error) {
        outcomes.push(error instanceof Stopped ? { file } : { file, failure: failureOf(error) })
      }
    }
    clearTimeout(long)
    this.now.value = null
    if (!this.waiting.value.length) this.long.value = false
    this.last.value = outcomes.flatMap(({ added }) => (added?.added ? [added.id] : []))
    return outcomes
  }

  async #one(file: Coming, { source, tags }: Details): Promise<Added & Told> {
    const { from, name, title, own, takeOver, confirm, move, back, of } = file
    const said = back ?? of
      ? { confirm }
      : { ...(!own && { title }), ...(takeOver && { take_over: true }), confirm, ...(source && { source }), ...(tags?.length && { tags }) }
    const told = (gone: number) => { if (this.now.value?.file === file) this.now.value = { ...this.now.value, gone } }
    if (typeof from === 'string') {
      const params = { ...said, mode: move ? 'move' : 'copy', once: crypto.randomUUID() }
      return of
        ? ended<Added>(this.level, ['library', of, 'put-back'], { ...params, path: from }, told)
        : ended<Added>(this.level, ['library', 'add'], { ...params, file: from }, told)
    }
    const sending = sendFile(this.level, from, { name, ...said, ...(of && { file: of }) }, told)
    this.now.value = { file, gone: 0, stop: sending.stop }
    return sending.answer
  }

  /** What takes back that files were added: they go to the trash, which `gone` says. */
  unadd(added: readonly Told[], gone: string): Undo {
    const runs_made = added.flatMap((one) => one.runs_made ?? [])
    return { ...takenBack({ runs_made }, () => { this.last.value = [] }, async (undo) => { await undo(); return gone }), level: this.level }
  }
}

/** Start a call that copies a file, and follow it to its end: its report, or why there is none. */
export async function ended<Report>(level: string, path: string[], body: object, told: (gone: number) => void = () => undefined): Promise<Report & Told> {
  const begun = await post<{ started: string }>(inLevel(level, ...path), body)
  const now = await follow(level, begun.started, ({ ended: over }) => over, ({ progress }) => { if (progress) told(progress.done) })
  const failure = failureIn(now)
  if (failure) throw failure
  return { ...now.report as Report, runs_made: now.runs_made }
}

const queues = shallowReactive(new Map<string, Queue>())
export function queueOf(level: string): Queue {
  const queue = queues.get(level) ?? new Queue(level)
  queues.set(level, queue)
  return queue
}
askBeforeLosing(() => [...queues.values()].some((queue) => queue.handing))

/** What a form does with files of its own once they are on their way: it left out `left` others, `open` shows
 * the page of one, and `back` has what was typed for those that were refused again: whether their reader has to open the
 * form for it. */
export interface Form { left: number; open: (id: string) => unknown; back: (refused: readonly Coming[]) => boolean }
/** Add files to a level's library and say what came of it, wherever their reader is by then. */
export async function addFiles(level: string, files: readonly Coming[], details: Details, { left, open, back: again }: Form): Promise<void> {
  const queue = queueOf(level)
  const outcomes = await queue.bring(files, details)
  const all = outcomes.flatMap(({ added }) => (added ? [added] : []))
  const made = all.filter(({ added }) => added)
  const [back, there] = [true, false].map((given) => outcomes.flatMap(({ file, added }) => (added && !added.added && !!file.back === given ? [added] : []))) as [(Added & Told)[], Added[]]
  const why = whyNot(outcomes)
  const others = outcomes.flatMap(({ file, failure }) => (failure ? [file] : []))
  const kept = others.length && again(others) ? keptFor(named(others.map(({ title }) => briefly(title)))) : ''
  const moved = all.some((one) => one.moved)
  const library = `${labelOf(level)}’s library`
  const isKnown = !outcomes.some(({ failure }) => failure?.unsure)
  const text = [
    made.length ? `Added ${made.length === 1 ? briefly(made[0]?.title ?? '') : counted(made.length, 'file')} to ${library}.` : back.length ? '' : isKnown ? `Nothing was added to ${library}.` : `What was added to ${library} is not known.`,
    ...back.map(({ title }) => `${briefly(title)} has its file again.`),
    ...there.map(({ title, status }) => `${briefly(title)} is here already${status === 'trashed' ? ', in the trash' : ''}.`).slice(0, 3),
    there.length > 3 ? `${there.length - 3} more are here already.` : '',
    left ? `${left} ${left === 1 ? 'was' : 'were'} left out.` : '',
    ...outcomes.filter(({ added, failure }) => !added && !failure).map(({ file }) => `Stopped: nothing of ${briefly(file.title)} was kept.`),
    moved ? 'What was moved is gone from where it was.' : '',
    kept,
  ].filter(Boolean).join(' ')
  const [one] = all
  const act = all.length === 1 && one ? { label: 'Open it', run: () => open(one.id) } : undefined
  // files that were moved have no way back, and one that was missing is not made missing again
  const undo = queue.unadd(made.length ? made : back, `${made.length === 1 ? 'It is' : 'They are'} in the library’s trash for 30 days. What you gave is where it was.`)
  const [first] = why
  if (first && !all.length && outcomes.length === 1) tellFailure({ ...first, hint: [first.hint, kept && KEPT].filter(Boolean).join(' ') }, undefined, awayFrom(level, 'a file was not added.', [whyIn(level), kept && KEPT].filter(Boolean).join(' ')))
  else if (why.length) partly(level, text, why, undo)
  else if (made.length || back.length) changed(text, undo, { act })
  else tell(text, { act, on: awayFrom(level, 'no file was added.') })
}

/** Some by their titles, of many the first three. */
const named = (titles: readonly string[]): string => `${titles.slice(0, 3).join(', ')}${titles.length > 3 ? ` and ${titles.length - 3} more` : ''}`

/** Why some were not added, each with its title: the same reason of several is said once. */
export function whyNot(outcomes: readonly Outcome[]): Issue[] {
  const by = new Map<string, { failure: Failure; titles: string[] }>()
  for (const { file, failure } of outcomes) {
    if (!failure) continue
    const same = by.get(`${failure.code} ${failure.message}`) ?? { failure, titles: [] }
    by.set(`${failure.code} ${failure.message}`, same)
    same.titles.push(briefly(file.title))
  }
  return [...by.values()].map(({ failure: { code, message, hint, unsure }, titles }) => ({ code, message: `${named(titles)}: ${message}`, hint, unsure }))
}
