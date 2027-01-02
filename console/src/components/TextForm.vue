<script setup lang="ts">
// A text of more than one line that something has: what it is about, a table's note. What is typed is
// its draft (`drafts.ts`), so Esc closes the form and nothing is lost; Discard throws it away, with
// Undo. Ctrl+Enter saves it: over the text it was made from, and over no other one unseen.
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { type Failure, failureOf, inLevel, post } from '../api'
import { useOneAtATime } from '../changes'
import { type Place, savedUndo, settle, useDraft } from '../drafts'
import { useOwnKeys } from '../keys'
import { changed, NAMES_NOTHING, tell, tellNotDone } from '../notices'
import { isNotRun } from '../sending'
import { visible } from '../text'
import type { Told } from '../undos'
import DraftLine from './DraftLine.vue'
import ErrorBox from './ErrorBox.vue'
import KeptLine from './KeptLine.vue'
import KeyButton from './KeyButton.vue'

type Saved = Told & Record<string, unknown>
const props = defineProps<{
  /** Whose text it is, and what saves it; null when nothing of it can be typed here. */
  place: Place | null
  /** The param of that which takes the text. */
  param: string
  /** What is saved now. */
  now: string
  /** Where a save is sent, in the level. */
  at: string[]
  /** What a save did, in words, by its answer. */
  said: (saved: Saved) => string
  /** Shows what there is: after a save, by its answer; and after an undo, or a save that was refused. */
  then: (saved?: Saved) => unknown
  /** Its name, for the field and in a sentence: `Description`. */
  label: string
  /** The button that opens it, as that says. */
  opens: string
  maxlength: number
  /** Why it can't be changed here. */
  fixed: string | null
}>()
const open = defineModel<boolean>('open', { required: true })
/** What had the focus here is gone, and nothing of the form is open. */
const emit = defineEmits<{ closed: [] }>()
useOwnKeys()
const draft = useDraft(() => props.place)
const typed = computed(() => draft.text?.texts[props.param] as string | undefined)
const text = computed(() => typed.value ?? props.now)
const its = computed(() => props.label.toLowerCase())
const was = computed(() => (draft.text?.was[props.param] ?? '') as string)
/** Whether what is saved is another text than the one the edit began from. */
const meanwhile = computed(() => typed.value !== undefined && !saving.value && was.value.trim() !== props.now.trim())

const box = useTemplateRef('box')
watch(open, async (is) => {
  await nextTick()
  if (is) box.value?.focus()
  else emit('closed')
})
const gone = () => (open.value ? box.value?.focus() : emit('closed'))
function type(now: string): void {
  refused.value = null
  const { param, now: saved } = props
  const isSaved = now === saved // typed back to what there is: no draft
  const before = isSaved || typed.value === undefined ? saved : was.value
  draft.keeper?.typed({ texts: { [param]: now }, was: { ...props.place?.named, [param]: before } }, isSaved)
}
// one that says what is saved by now is none: it was saved from another page, say
watch(() => typed.value !== undefined && typed.value.trim() === props.now.trim() && !open.value, (is) => {
  if (is && draft.keeper) settle(draft.keeper)
}, { immediate: true })

let left = false
onBeforeUnmount(() => { left = true })
const { alone } = useOneAtATime()
const saving = ref(false)
const refused = shallowRef<Failure | null>(null)
const discard = () => alone(async () => {
  if (draft.text && !await draft.discard(() => { if (!left) open.value = true })) return
  open.value = false
})
/** Save what is typed in the place of the text that `over` is. */
const save = (over: string) => alone(async () => {
  const { place, param, at, said, then } = props
  const { keeper, text: sent } = draft
  refused.value = null
  if (!keeper || !place) return
  const saves = sent && text.value.trim() !== over.trim() ? draft.saves() : null
  if (!sent || !saves) {
    if (sent) settle(keeper)
    open.value = false
    return tell(`Nothing changed: the ${its.value} says so already.`, { on: NAMES_NOTHING })
  }
  saving.value = true
  try {
    const saved = await post<Saved>(inLevel(place.level, ...at), { [param]: text.value, was: over, draft: saves.draft })
    void saves.over(true)
    changed(said(saved), savedUndo(keeper, sent, saved, () => then()))
    await then(saved)
    const { text: since } = keeper.state
    if (!since) open.value = false
    else if (since.was[param] === sent.was[param]) { // typed while it was saved: an edit of what is saved now
      const now = String(sent.texts[param]).trim()
      keeper.typed({ ...since, was: { ...since.was, [param]: props.now.trim() === now ? props.now : now } })
    }
  } catch (error) {
    const why = failureOf(error)
    void saves.over(isNotRun(why) ? null : false).then(async (isWell) => { // the answer alone was lost
      if (!isWell) return
      refused.value = null
      open.value = false
      tell(`The ${its.value} was saved after all.`, { on: NAMES_NOTHING })
      await then()
    })
    if (left) tellNotDone(place.level, why, visible(place.name).replace(/^./, (first) => first.toUpperCase()), 'saved')
    else refused.value = why
    await then()
  } finally {
    saving.value = false
  }
})
function press(): void {
  if (meanwhile.value) tell(`The ${its.value} was changed since you began`, { hint: 'Read it first, or save yours over it.', on: NAMES_NOTHING })
  else void save(typed.value === undefined ? props.now : was.value)
}
</script>

<template>
  <div class="stack text-form">
    <DraftLine :draft="draft" :opens="opens" :open="open" :fixed="fixed" @back="open = true" @gone="gone" />
    <template v-if="open">
      <div v-if="meanwhile" class="row changed-since" role="alert">
        <span class="grow"><b>The {{ its }} was changed since you began.</b> {{ now ? `It says now: ${visible(now)}` : 'It is empty now.' }}</span>
        <KeyButton act="mine" :unavailable="fixed" @press="save(now)">Save mine over it</KeyButton>
      </div>
      <textarea
        ref="box" :value="text" :aria-label="label" rows="4" :maxlength="maxlength" autocomplete="one-time-code" form="nowhere"
        @input="type(($event.target as HTMLTextAreaElement).value)"
      />
      <div class="row end">
        <span class="muted small grow"><slot /> <KeptLine v-if="draft.keeper && draft.text" :state="draft.keeper.state" esc /><template v-else>Esc keeps what you typed, and closes this.</template></span>
        <KeyButton v-if="draft.text" alike @press="discard">Discard</KeyButton>
        <KeyButton act="cancel" @press="open = false">Close</KeyButton>
        <KeyButton act="doIt" look="main" :unavailable="fixed" @press="press">Save</KeyButton>
      </div>
      <ErrorBox v-if="refused" :issue="refused" />
    </template>
  </div>
</template>
