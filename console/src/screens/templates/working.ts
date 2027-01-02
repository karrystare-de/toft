// A template as its page works on it: what is used now, what is typed over it, which is its draft
// (`drafts.ts`) until it is saved, and what saves it, drops it and goes back to the built-in one.
// A save says which version it was typed over, and takes the place of no other one unseen.
import { computed, onBeforeUnmount, proxyRefs, ref, shallowRef, watch } from 'vue'
import { Failure, failureOf, get, inLevel, type Issue, post, warningsIn } from '../../api'
import { useOneAtATime } from '../../changes'
import { savedUndo, settle, type Texts, useDraft } from '../../drafts'
import { labelOf, notActive } from '../../levels'
import { awayFrom, changed, tell, tellNotDone } from '../../notices'
import { usePoll } from '../../poll'
import { isNotRun } from '../../sending'
import { many, visible } from '../../text'
import { changedSince, inPage, keep, takenBack, type Undo } from '../../undos'
import { useKept } from '../../visits'
import { bare, capital, documentOf, type Field, SAVE, type Saved, type Template, wordOf } from './shapes'

/** A field of the level's own, as it is kept: `own` is said of each by where it stands. */
export type Own = Omit<Field, 'own'>
const plainOf = ({ name, help, choices, default: starts }: Own): Own => ({ name, help, choices, default: starts })
export const ownOf = (fields: readonly Field[]): Own[] => fields.filter(({ own }) => own).map(plainOf)
export const isSameField = (one: Own, other: Own): boolean => JSON.stringify(plainOf(one)) === JSON.stringify(plainOf(other))
/** What the operation takes to make the fields `was` those that they are `now`. */
export function changesOf(was: readonly Own[], now: readonly Own[]): Record<string, object> {
  const before = (name: string) => was.find((one) => one.name === name)
  const isOther = ({ name, choices, default: starts }: Own) => {
    const old = before(name)
    return !old || old.default !== starts || JSON.stringify(old.choices) !== JSON.stringify(choices)
  }
  const others = now.filter(isOther)
  const helps = now.filter(({ name, help }) => (before(name)?.help ?? '') !== help)
  const gone = was.filter(({ name }) => !now.some((one) => one.name === name)).map(({ name }) => name)
  return {
    ...(others.length ? { fields: Object.fromEntries(others.map(({ name, choices }) => [name, choices.join('|')])), starts: Object.fromEntries(others.map((one) => [one.name, one.default])) } : {}),
    ...(helps.length ? { field_help: Object.fromEntries(helps.map(({ name, help }) => [name, help])) } : {}),
    ...(gone.length ? { drop: gone } : {}),
  }
}

/** What is typed, whole: a draft holds only what of it is another text than was there. */
export interface Typed { text: string; own: Own[] }
export type Working = ReturnType<typeof useWorking>

export function useWorking(level: string, name: string) {
  const page = shallowRef<Template | null>(null)
  useKept('template', page)
  const saving = ref(false)
  const isTheirs = level !== 'personal' && name.startsWith('personal:')
  const { failure, now: reload } = usePoll<Template>({
    ask: (signal) => get(inLevel(level, 'templates', name), {}, signal),
    got: (answer) => { page.value = answer },
    every: () => (saving.value ? null : 10_000),
    own: 'failure',
  })
  /** Why nothing of it can be changed here. */
  const fixed = computed(() => (isTheirs ? 'It is Personal’s: use it here to have a copy to change' : notActive(level)))
  const draft = useDraft(() => (isTheirs ? null : { level, save: SAVE, of: wordOf(name), name: `the ${name} template` }))

  const saved = computed((): Typed => ({ text: page.value?.text ?? '', own: ownOf(page.value?.fields ?? []) }))
  const textsOf = ({ text, own }: Typed) => ({ text, fields: JSON.stringify(own.map(plainOf)) })
  const isSame = (one: Typed, other: Typed) => JSON.stringify(textsOf(one)) === JSON.stringify(textsOf(other))
  const typed = computed(() => draft.text?.texts as Partial<ReturnType<typeof textsOf>> | undefined)
  const now = computed((): Typed => ({
    text: typed.value?.text ?? saved.value.text,
    own: typed.value?.fields === undefined ? saved.value.own : JSON.parse(typed.value.fields) as Own[],
  }))
  const version = computed(() => page.value?.version ?? 0)
  const isSaid = (one: Typed) => isSame(one, saved.value)
  const isTyped = computed(() => !!typed.value && !isSaid(now.value))
  /** Whether another version is used than the one that it was typed over. */
  const meanwhile = computed(() => isTyped.value && !saving.value && Number(draft.text?.was.after) !== version.value)

  /** Have `next` as what is typed: over the version it began from, or the one there is. */
  function type(next: Typed): void {
    const was = draft.text?.was ?? { after: String(version.value), ...textsOf(saved.value) }
    const texts = Object.fromEntries(Object.entries(textsOf(next)).filter(([param, text]) => was[param] !== text)) as Texts
    draft.keeper?.typed({ texts, was }, !Object.keys(texts).length || isSaid(next))
  }
  // what says the same as is saved by now is no draft: it was saved on another page, say
  watch(() => !!page.value && !!typed.value && !saving.value && isSaid(now.value), (is) => {
    if (is && draft.keeper) settle(draft.keeper)
  }, { immediate: true })

  let left = false
  onBeforeUnmount(() => { left = true })
  const refused = shallowRef<Failure | null>(null)
  /** What the last save said besides, while the version that it made is used: a section that toft itself reads is
   * gone, say. It stays until its reader closes it. */
  const besides = shallowRef<{ version: number; issues: Issue[] }>({ version: 0, issues: [] })
  const warnings = computed(() => (besides.value.version === version.value ? besides.value.issues : []))
  const close = (): void => { besides.value = { version: 0, issues: [] } }
  const { alone, making } = useOneAtATime()
  const here = visible(labelOf(level))
  const called = `${here}’s ${name} template`
  const documents = () => (page.value ? documentOf(page.value) : 'document')
  const stay = () => {
    const made = page.value?.documents ?? 0
    return made ? ` New ones start from it; the ${many(made, documents())} made before ${made === 1 ? 'stays as it is' : 'stay as they are'}.` : ' New ones start from it.'
  }

  /** Save what is typed in the place of the version `after`. */
  const save = (after: number) => alone(async () => {
    refused.value = null
    const { keeper, text: sent } = draft
    const [all, saves] = [now.value, draft.saves()]
    if (!keeper || !sent || !saves) return
    saving.value = true
    try {
      const answer = await post<Saved>(inLevel(level, 'templates', name, 'save'), {
        ...(sent.texts.text === undefined ? {} : { text: all.text }), ...changesOf(saved.value.own, all.own), after, draft: saves.draft,
      })
      // what was sent is what is used, until the server says it itself: the text would jump there and back
      if (page.value) page.value = { ...page.value, own: true, version: answer.version, text: all.text, fields: [...page.value.fields.filter(({ own }) => !own), ...all.own.map((one) => ({ ...one, own: true }))] }
      void saves.over(true)
      besides.value = { version: answer.version ?? 0, issues: warningsIn(answer) }
      changed(
        answer.changed ? `Saved ${called} (docs.template_save).${stay()}` : 'Nothing changed: the template says so already.',
        answer.changed ? savedUndo(keeper, sent, answer, reload) : undefined, { warnings: left ? besides.value.issues : undefined, on: awayFrom(level, 'nothing changed, as the template says so already.') },
      )
      const { text: since } = keeper.state
      if (since) keeper.typed({ ...since, was: { after: String(answer.version), ...textsOf(all) } }) // typed while it was saved
    } catch (error) {
      const why = failureOf(error)
      void saves.over(isNotRun(why) ? null : false).then(async (isWell) => { // the answer alone was lost
        if (!isWell) return
        refused.value = null
        tell(`${capital(called)} was saved after all.`, { on: awayFrom(level, 'a template was saved after all.') })
        await reload()
      })
      if (left) tellNotDone(level, why, capital(called), 'saved')
      else refused.value = why
    } finally {
      saving.value = false
    }
    await reload() // after that: while it is saved nothing more is asked, nor planned
  })

  /** Use the built-in one again. The level's own is kept, with each of its versions. */
  const reset = () => alone(async () => {
    refused.value = null
    try {
      const answer = await post<Saved>(inLevel(level, 'templates', name, 'reset'), { after: version.value })
      changed(`New ${documents()}s in ${here} start from the built-in template again (docs.template_reset).`, takenBack(level, answer, reload), { hint: 'What was there is kept among its earlier versions.' })
    } catch (error) {
      const why = failureOf(error)
      if (left) tellNotDone(level, why, capital(called), 'dropped', { not: `${capital(called)} is still used` })
      else refused.value = why
    }
    await reload()
  })

  /** The way back of a change of what is typed: `back` puts in again what it took. It works in the draft, so also
   * once this page was left. */
  const undoing = (back: () => string | undefined): Undo => inPage(level, 'the text of a template was changed, but not saved yet', async () => {
    if (fixed.value) throw changedSince(fixed.value)
    return back()
  })
  /** The way back from `there` to `before`, which it took the place of. When something was typed since, it says so
   * and does nothing at first; the next press does it, and what was typed since has a way back of its own. */
  function backTo(before: Typed, there: Typed): Undo {
    let isTold = false
    return undoing(() => {
      const since = now.value
      const isTouched = !isSame(since, there)
      if (isTouched && !isTold) {
        isTold = true
        throw new Failure({ code: 'TYPED_SINCE', message: `something was typed in ${called} since`, hint: 'It would go out of the text.', level })
      }
      if (isTouched) keep(`Took out what was typed since in ${called}.`, backTo(since, before))
      type(before)
      return isTouched ? 'What was typed after that is out too: Undo once more has it back.' : undefined
    })
  }
  /** Have `next` in the place of all that is there, unsaved: an earlier version, say. */
  function replace(next: Typed, said: string): void {
    const before = now.value
    type(next)
    changed(said, backTo(before, next))
  }

  return proxyRefs({
    page, failure, reload, fixed, draft, saved, now, version, isTyped, meanwhile, saving, making, refused, type, save, reset, replace, undoing, warnings, close,
    level, name, isTheirs, kind: computed(() => page.value?.kind ?? bare(name)),
  })
}
