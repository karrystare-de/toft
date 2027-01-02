// The promote of each level that is being worked on: what is picked, changed and found, in the
// page's memory alone. It outlives the page, so a look at something else loses no change, and two
// pages of one level are at the same promote. Only a reload or the browser's end would lose the
// changes, and those ask first.
import { computed, type ComputedRef, effectScope, ref, type Ref, shallowRef, watch } from 'vue'
import { Failure, failureOf, inLevel, type Issue, post, sayLast } from '../../api'
import { changed, NAMES_NOTHING, tell } from '../../notices'
import { many as counted, visible } from '../../text'
import { unsavedNow } from '../../unsaved'
import { changedSince, inPage } from '../../undos'
import { followAt } from '../search/started'
import { fromField, inField } from './lines'
import type { Call, Finding, Made, Thing } from './shapes'
import { foundAgain } from './words'
import {
  askedOf, change, doubted, isStale, mineOf, nameOf, nextToDo, nothing, pick, replace, sameMine, say, scanned, textOf, unsaved,
  type Verdict, verdictOf, without, type Work,
} from './work'

/** A text that is being typed, and kept in its copy once the owner says so. */
interface Draft { id: string; part: string; typed: string }
/** What a promote made, and why not all of it. */
export interface Done {
  runId: string | null
  rows: (Made & { type: string; kind: string | null; original: string })[]
  failure: Issue | null
  warnings: Issue[]
}
export type Promote = ReturnType<typeof newPromote>

/** Start a dry run or the copies, and wait for the end. When the browser's page goes before it, the
 * console is told that nobody will ask: its answer holds the texts of the copies. */
async function run(level: string, what: 'scan' | 'copy', body: object, told: (failure: Failure | null) => void): Promise<Call> {
  const { started } = await post<{ started: string }>(inLevel(level, 'promote', what), { ...body, once: crypto.randomUUID() })
  const path = inLevel(level, 'promote', 'calls', started)
  const leave = () => sayLast(`${path}/left`, {})
  window.addEventListener('pagehide', leave)
  try {
    return await followAt<Call>(path, started, ({ ended }) => ended, { told })
  } finally {
    window.removeEventListener('pagehide', leave)
  }
}

function newPromote(level: string) {
  const work = shallowRef<Work>(nothing())
  const draft: Ref<Draft | null> = ref(null)
  const selected = ref<string | null>(null)
  const running = ref<'scan' | 'copy' | null>(null)
  const failure = shallowRef<Issue | null>(null) // of the last dry run or promote
  const unanswered = shallowRef<Failure | null>(null)
  const warnings = shallowRef<Issue[]>([])
  const done = shallowRef<Done | null>(null)

  /** The work as it is once the text that is typed now is kept. */
  const now: ComputedRef<Work> = computed(() => (draft.value ? withDraft(work.value, draft.value) : work.value))
  const verdict: ComputedRef<Verdict> = computed(() => verdictOf(now.value))
  /** The copy that shows. */
  const shown = computed(() => {
    const { picked } = work.value
    return picked.find(({ id }) => id === selected.value) ?? picked[0] ?? null
  })

  /** Make a change of one copy, and say so with an Undo that takes back this change alone. */
  function make(id: string, to: Work, text: string): void {
    const before = mineOf(work.value, id)
    work.value = to
    const after = mineOf(to, id)
    changed(text, inPage(level, 'a copy on the Promote page was changed', async () => {
      if (!sameMine(mineOf(work.value, id), after)) {
        throw changedSince('the copy was changed since')
      }
      work.value = change(work.value, id, { name: undefined, ...before })
      selected.value = id
    }))
  }
  const called = (id: string) => visible(nameOf(work.value, id))

  /** Keep the text that is typed, before anything else is done with the copy. */
  function keepDraft(quiet = true): void {
    const typed = draft.value
    if (!typed) return
    const to = withDraft(work.value, typed)
    draft.value = null
    if (sameMine(mineOf(to, typed.id), mineOf(work.value, typed.id))) return
    if (quiet) work.value = to
    else make(typed.id, to, `The copy of ${called(typed.id)} is changed. Scan again to see what is left`)
  }
  function edit(id: string, part: string): void {
    const text = textOf(work.value, id, part)
    if (text !== null) draft.value = { id, part, typed: inField(text) }
  }
  /** Leave the text as it was before it was typed on. */
  function cancelDraft(): void {
    const typed = draft.value
    const lost = !!typed && now.value !== work.value && !sameMine(mineOf(now.value, typed.id), mineOf(work.value, typed.id))
    draft.value = null
    if (lost) {
      const was = mineOf(work.value, typed.id)
      changed('What you typed was left out', inPage(level, 'what was typed was discarded', async () => {
        if (!sameMine(mineOf(work.value, typed.id), was)) throw changedSince('the copy was changed since')
        if (draft.value) keepDraft()
        draft.value = typed
        selected.value = typed.id
      }))
    }
  }
  function show(id: string): void {
    if (draft.value && draft.value.id !== id) keepDraft()
    selected.value = id
  }

  const rename = (id: string, name: string) => { work.value = change(work.value, id, { name }) }
  /** Put `by` where a finding is, and wherever else the copy says the same; false when `by` is empty. */
  function replaceIt(id: string, whole: string, by: string): boolean {
    if (!by.trim()) {
      tell('Type what to put in its place first')
      return false
    }
    keepDraft()
    const { work: to, places } = replace(work.value, id, whole, by)
    if (places) make(id, to, `Replaced in ${counted(places, 'place')} of the copy. Scan again to see what is left`)
    else tell('It is no longer in the copy. Scan again to see what is left')
    return true
  }
  /** Leave a copy out, or take it along again; the next one with something to do shows then. */
  function toggle(id: string): void {
    keepDraft()
    const out = !mineOf(work.value, id).out
    make(id, change(work.value, id, { out }), out ? `Left out: ${called(id)} stays in ${visible(level)}` : `${called(id)} comes along again`)
    if (out) selected.value = nextToDo(work.value) ?? id
  }

  /** Scan everything as it is now. What the owner does meanwhile is kept, and is to be scanned. */
  async function scan(): Promise<void> {
    if (running.value || !work.value.picked.length) return
    keepDraft()
    const asked = work.value
    const again = !!asked.scan
    begin('scan')
    try {
      const call = await run(level, 'scan', askedOf(asked), (told) => { unanswered.value = told })
      if (work.value.picked.length === 0) return // it was given up meanwhile
      const [error] = call.errors
      if (error) {
        failure.value = error
        work.value = doubted(work.value)
        return
      }
      warnings.value = call.warnings
      work.value = scanned(work.value, asked, call)
      if (again) tell(foundAgain(verdict.value), { on: NAMES_NOTHING })
      else selected.value = nextToDo(work.value) ?? null
    } catch (error) {
      failure.value = failureOf(error)
    } finally {
      end()
    }
  }
  /** Copy what is left in, once nothing is open; what was made, or null when nothing was. */
  async function confirm(): Promise<Done | null> {
    if (running.value || draft.value || verdict.value.is !== 'clean') return null
    const asked = work.value
    begin('copy')
    try {
      const call = await run(level, 'copy', askedOf(asked), (told) => { unanswered.value = told })
      return finish(asked, call)
    } catch (error) {
      failure.value = failureOf(error)
      work.value = doubted(work.value) // it may have been done: a scan says which names are taken
      return null
    } finally {
      end()
    }
  }
  function finish(asked: Work, call: Call): Done | null {
    const error = call.errors[0] ?? null
    if (!call.made.length) {
      failure.value = error
      work.value = doubted(work.value)
      return null
    }
    const rows = call.made.flatMap((made) => {
      const copy = asked.scan?.copies[made.id]
      return copy ? [{ ...made, type: copy.type, kind: copy.kind, original: copy.original }] : []
    })
    // what was left out is done with too, unless something is still to be copied
    const gone = error ? call.made.map(({ id }) => id) : asked.picked.map(({ id }) => id)
    work.value = doubted(without(work.value, gone))
    selected.value = null
    return (done.value = { runId: call.run_id, rows, failure: error, warnings: call.warnings })
  }
  function begin(what: 'scan' | 'copy'): void {
    running.value = what
    failure.value = null
    unanswered.value = null
  }
  function end(): void {
    running.value = null
    unanswered.value = null
  }

  return {
    level, work, now, draft, selected, running, failure, unanswered, warnings, done, verdict, shown,
    pick: (thing: Thing) => { work.value = pick(work.value, thing) },
    /** Forget everything that was picked, with the changes of its copies. */
    empty(): void {
      const before = work.value
      const lost = unsaved(before)
      draft.value = null
      failure.value = null
      const none = work.value = nothing()
      if (!lost) return
      changed(`Picked none: ${counted(lost, 'changed copy', 'changed copies')} left out`, inPage(level, 'the changed copies on the Promote page were discarded', async () => {
        if (work.value !== none) throw changedSince('others were picked')
        work.value = before
      }))
    },
    drop: (id: string) => { work.value = without(work.value, [id]) },
    show, edit, keepDraft, cancelDraft, rename, replaceIt, toggle, scan, confirm,
    isStale: (id: string) => isStale(now.value, id),
    /** What is around a finding, as the scan had it: a whole word. */
    wholeOf(id: string, { part, first, last }: Finding): string {
      return work.value.scan?.copies[id]?.parts.find(({ name }) => name === part)?.text?.slice(first, last) ?? ''
    },
  }
}
/** `work` with the text that is typed in its copy. */
function withDraft(work: Work, { id, part, typed }: Draft): Work {
  const was = textOf(work, id, part)
  return was === null || inField(was) === typed ? work : say(work, id, part, fromField(was, typed))
}

const all = new Map<string, Promote>()
/** The promote of a level, the same one for every page that shows it. */
export function promoteOf(level: string): Promote {
  const had = all.get(level)
  if (had) return had
  // it goes on when the page that asked for it first is gone
  const made = effectScope(true).run(() => {
    const one = newPromote(level)
    watch(() => unsaved(one.now.value) > 0, listen, { flush: 'post' })
    return one
  }) as Promote
  all.set(level, made)
  return made
}
/** For a test, which leaves nothing for the next one. */
export function forgetPromotes(): void {
  all.clear()
  listen()
}

/** The browser asks before a page goes that has changes nothing else keeps. */
const stay = (event: Event): void => event.preventDefault()
function listen(): void {
  const any = [...all.values()].some(({ now }) => unsaved(now.value) > 0)
  unsavedNow[any ? 'add' : 'delete'](all)
  window[any ? 'addEventListener' : 'removeEventListener']('beforeunload', stay) // only while there is one: it keeps a page out of the browser's memory
}
