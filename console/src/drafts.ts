// What is typed for a task, an initiative, a description or a table's note, and is not saved: its
// draft on the server, as a query has one (`typed.ts`), by the operation that would save it and by
// what that is of (src/toft/artifacts/drafts.py). It is there two seconds after the first letter
// that the server does not have yet: such a text is short, so all of it is sent each time.
import { computed, nextTick, onBeforeUnmount, proxyRefs, ref, shallowReactive, shallowRef, watch } from 'vue'
import { get, inLevel } from './api'
import { attempt, changed, heard } from './notices'
import { usePoll } from './poll'
import { visible } from './text'
import { type Keeper as KeeperOf, keepTyped, type Now, type Save, type Writing } from './typed'
import { inPage, takenBack, type Told, type Undo } from './undos'

const LONGEST = 2000 // ms

/** What is typed for the params of an operation, each by its name. */
export type Texts = Readonly<Record<string, string | string[]>>
/** What was typed, and what each of it said when that was begun. */
export interface Typing { texts: Texts; was: Texts }
/** The text as its writer takes it elsewhere: each with its param's name, when there are more. */
export function plain({ texts }: Typing): string {
  const all = Object.entries(texts).map(([name, text]) => [name, Array.isArray(text) ? text.join(', ') : text] as const)
  return all.length === 1 ? all[0]?.[1] ?? '' : all.map(([name, text]) => `${name}: ${text}`).join('\n')
}
/** What the server says of it. */
export interface NowTyped extends Now { save: string; of: string; texts: Texts | null; was: Texts | null }
interface LeftOut { lines: Record<string, number[]>; texts: string[]; rest: Texts }
export type Keeper = KeeperOf<Typing, NowTyped>

/** Where something is typed: the operation that saves it, what it is of (none: what that operation
 * makes), and how a notice calls it (`a new task`). `named`: the param that names a thing which is no
 * artifact, and that name; its draft is found by it once the thing is gone. */
export interface Place { level: string; save: string; of?: string; name: string; named?: Texts }
type Where = Omit<Place, 'name' | 'named'>

const pathOf = ({ save, of }: Where) => ['drafts', of ? `${save}:${of}` : save]
const keyOf = (place: Where) => JSON.stringify([place.level, ...pathOf(place)])
const all = shallowReactive(new Map<string, Keeper>())
export function draftOf(place: Where): Keeper {
  const { level, save, of = '' } = place
  const found = all.get(keyOf(place)) ?? keepTyped<Typing, NowTyped, LeftOut>({
    level, path: pathOf(place), longest: LONGEST, none: {},
    isIts: (now) => now.save === save && now.of === of,
    read: ({ texts, was }) => texts && { texts, was: was ?? {} },
    without: ({ was }, { rest }) => ({ texts: rest, was }),
    plain,
    words: ({ texts }) => JSON.stringify(Object.entries(texts).sort(([a], [b]) => (a < b ? -1 : 1))),
  })
  all.set(keyOf(place), found)
  return found
}

/** Nothing is typed at `place` any more, nor ever again. */
export const forgetDraft = (place: Where): void => { all.delete(keyOf(place)) }

const NOTHING: Typing = { texts: {}, was: {} }
/** What was typed is saved, or was never another text: it is no draft any more. It is told to the
 * server until that has it, as any text is. */
export function settle(keeper: Keeper): void {
  keeper.typed({ ...NOTHING }, true)
  keeper.hurry()
}
/** The Undo of a save of what was `typed`, by its answer: that is not saved any more, so it is the
 * draft again. When something else is typed there by now, it says so and does nothing at first, and
 * the next press undoes it all the same. `then` shows what there is, which is first: a draft that says
 * what is saved is none. */
export function savedUndo(keeper: Keeper, typed: Typing, saved: Told, then: () => unknown): Undo {
  let isTold = false
  return takenBack(keeper.level, saved, undefined, async (undo) => {
    if (!isTold) await keeper.free().catch((why: unknown) => { isTold = true; throw why })
    await undo().finally(then)
    await nextTick()
    return await keeper.reopen(typed) ? undefined : 'What was typed since is still the draft, so the text that was saved is not back as one.'
  })
}

/** A save of what is typed, and the draft that it is of, for the console. */
export type Saving = Omit<Save<Typing>, 'draft'> & { draft: Writing & Typing & { of: string } }
/** The save of what is typed in `keeper`, which is a draft `of` that; null when nothing is typed. */
export function savesOf(keeper: Keeper, of = ''): Saving | null {
  const save = keeper.saves()
  return save && { ...save, draft: { of, ...save.draft, ...save.text } }
}
export type Draft = ReturnType<typeof useDraft>
/** The draft of the place that a component shows, for as long as it shows it; null when nothing is
 * typed there, such as one of personal's in a tenant. */
export function useDraft(place: () => Place | null) {
  const key = () => { const now = place(); return now && keyOf(now) }
  const called = () => visible(place()?.name ?? '')
  const keeper = shallowRef<Keeper | null>(null)
  const isKnown = ref(false)
  watch(key, () => {
    const now = place()
    keeper.value?.leave()
    keeper.value = now && draftOf(now)
    keeper.value?.shows(called())
    isKnown.value = false
  }, { immediate: true, flush: 'sync' })
  onBeforeUnmount(() => keeper.value?.leave())
  const { failure } = usePoll<{ typed: NowTyped } | null>({
    ask: async (signal) => {
      const now = place()
      return now && get(inLevel(now.level, ...pathOf(now), 'typed'), {}, signal)
    },
    got: (answer) => {
      const its = keeper.value
      const was = answer && its?.seen(answer.typed)
      isKnown.value = true
      if (!its || !was) return
      const now = its.state.text
      heard(
        now ? `Another text was typed elsewhere for ${called()}, and shows now` : `What was typed for ${called()} was saved or thrown away elsewhere`,
        its.level, () => its.back(was, now),
      )
    },
    every: () => (key() ? 10_000 : null),
    key,
    own: 'failure',
  })
  const text = computed(() => keeper.value?.state.text ?? null)

  /** Throw it away, with Undo; `then` once it is there again. */
  async function discard(then: () => void = () => undefined): Promise<boolean> {
    const [its, name] = [keeper.value, called()]
    let was: Typing | null = null
    if (!its || !await attempt(async () => { was = await its.discard() })) return false
    const [back, now] = [was as Typing | null, its.state.text]
    if (back) {
      changed(`Discarded what was typed for ${name}${now ? ': what was typed elsewhere shows now' : ''}`, inPage(its.level, 'what was typed was discarded', async () => {
        await its.back(back, now)
        then()
      }))
    }
    return true
  }
  /** What is typed is about to be saved by a request, which takes `draft` with it: the console drops
   * that once it is saved, whether this page is there still or not. */
  function saves(): Saving | null {
    const now = place()
    return now && keeper.value ? savesOf(keeper.value, now.of) : null
  }
  return proxyRefs({
    keeper, text, discard, called, saves,
    /** Its address, for the form that it is typed in. */
    at: computed(() => key() ?? ''),
    /** Whether the server said what it has; or it can't, and what this page knows is all there is. */
    isKnown: computed(() => isKnown.value || !!failure.value || !place()),
  })
}

/** For a test: a page that starts anew has none. */
export function forgetDrafts(): void {
  for (const one of all.values()) one.drop()
  all.clear()
}
