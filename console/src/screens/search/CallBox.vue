<script setup lang="ts">
// An operation's own form over a page, with what the page knows filled in: a page never has a
// second form of what an operation takes. The call goes on without the box: a notice says how it
// ended, with Undo when it can be taken back, and `then` shows what there is now, wherever the
// reader is by then: after the call, with how it ended, and after an Undo. What a page shows
// above the form, such as what the call would do, is in the slot, which is given what is filled in by
// then; `waits` holds the form back until that is there. What it says of the values as they are typed, under them, is in the slot `typed`.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel } from '../../api'
import DraftLine from '../../components/DraftLine.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import { type Draft, savedUndo, type Saving, type Typing } from '../../drafts'
import { focusIfLost } from '../../focus'
import { KEPT, type Sent } from '../../forms'
import { useOpener } from '../../keys'
import { pageIn } from '../../levels'
import { awayFrom, changed, failedFrom, namesNothing, nextAct, tell, tellFailure } from '../../notices'
import { visible } from '../../text'
import { takenBack, type Undo } from '../../undos'
import { type Form, nothing, type Problem, type Started, type Values } from './form'
import type { Left } from './left'
import RunForm from './RunForm.vue'
import { failureIn, follow, type Goes } from './started'

const props = defineProps<{
  level: string; operation: string; filled: Values; then?: (ended?: Started) => unknown
  /** What the call is of, in place of its operation's name. */
  title?: string
  /** What goes with the call as it is, without a field for it. */
  sent?: Record<string, string>
  /** `undo` brings back what it loses: nothing is asked first. */
  undone?: boolean
  /** The optional params that show at once; the others wait under Options. */
  shown?: string[]
  waits?: boolean
  /** Where what is typed is kept, for who opens the box again. */
  keeps?: Left
  /** What is typed is this draft, which the server keeps until the call ended well. The page shows it
   * while the box is closed (`DraftLine.vue`). */
  draft?: Draft
  /** The box stays until the call ended: what was typed is still there when it was refused. */
  stays?: boolean
  /** What its button says, for `Run`. */
  does?: string
  /** What is filled in is what the slot is about: it does not show, and can't be changed. */
  fixed?: boolean
  /** What is filled in is what there is: only what is changed goes with the call. */
  edits?: boolean
  /** The values once one of them is another, for one that goes with it (`RunForm`). */
  follows?: (now: Values, changed: string) => Values
  /** What was done, in words, made of the call's report. */
  said?: (report: Record<string, unknown>) => string
  /** Told how the call goes, from its start until it has ended (null). */
  see?: (now: Started | null) => void
}>()
/** `begun`: a call was started. `done`: the box can go, whether one was or not. */
const emit = defineEmits<{ begun: []; done: [] }>()
useOpener()
const router = useRouter()
const form = shallowRef<Form | null>(null)
const typed = shallowRef<Record<string, unknown>>({ ...props.filled })
onMounted(async () => {
  try {
    form.value = await get<Form>(inLevel(props.level, 'commands', props.operation))
  } catch (error) {
    tellFailure(failureOf(error))
    emit('done')
  }
})
const box = useTemplateRef('box')
const first = () => box.value?.querySelector<HTMLElement>('.run-form :is(input, textarea, select):not([disabled])')
  ?? box.value?.querySelector<HTMLElement>('.run-form button')
watch(() => props.waits, async () => { // the form came: its first field has the keyboard
  await nextTick()
  first()?.focus()
})

// -- its draft: what is typed that is not what was filled in ---------------------------------------

const opened = shallowRef<Values>({ ...props.filled }) // what there is may change under the form
const which = ref(0) // a text that was typed elsewhere has a form of its own
let mine: Typing | null = props.draft?.text ?? null // what the form shows
const keeping: Left | undefined = props.draft ? {
  isDraft: true,
  get at() { return props.draft?.at ?? '' },
  now: () => ({ ...(props.draft?.text?.texts as Values | undefined) }), // also once this is gone, by which time it may be another
  keep(values) {
    const [was, fields] = [mine?.was ?? {}, form.value?.fields ?? []]
    const other = Object.entries(values).flatMap(([name, value]) => {
      const field = fields.find((one) => one.name === name)
      const before = opened.value[name] ?? (field ? nothing(field) : '')
      return JSON.stringify(value) === JSON.stringify(before) ? [] : [[name, value, was[name] ?? before] as const]
    })
    mine = { texts: Object.fromEntries(other.map(([name, value]) => [name, value])), was: Object.fromEntries(other.map(([name, , before]) => [name, before])) }
    props.draft?.keeper?.typed(mine)
  },
  drop() {
    mine = null
    props.draft?.keeper?.typed({ texts: {}, was: {} }, true)
  },
  saves() {
    const save = props.draft?.saves() ?? null
    return save && { ...save, over: (isWell) => (isWell === null ? unsure(save) : save.over(isWell)) }
  },
} : props.keeps
/** It was typed on while it was saved: that is of what there is by now. */
async function goesOn(): Promise<void> {
  await nextTick() // the page says it
  if (left || !props.draft || !mine) return
  opened.value = { ...props.filled }
  const { texts } = mine
  mine = null
  keeping?.keep({ ...opened.value, ...(texts as Values) })
}
watch(() => props.draft?.text ?? null, async (now) => {
  if (!props.draft || now === mine) return
  mine = now
  opened.value = { ...props.filled }
  which.value += 1
  await nextTick()
  focusIfLost(first())
}, { flush: 'sync' })
async function discard(): Promise<void> {
  if (await props.draft?.discard()) emit('done')
}

const refused = shallowRef<Started['errors']>([])
let left = false
onBeforeUnmount(() => { left = true })

/** What it said of one of the form's fields shows there; the rest beside the form. */
const wrong = computed(() => (refused.value ?? []).flatMap(({ field, message, hint }): Problem[] => (isShown(field) ? [{ field, message, hint: hint ?? null }] : [])))
const isShown = (name: string | null): name is string => !!form.value?.fields.some((field) => field.name === name) && !(name && name in (props.sent ?? {}))
const besides = computed(() => (refused.value ?? []).filter(({ field }) => !isShown(field)))

/** Nobody said how the call of `save` ended. When it was made after all, there is no form to go on with. */
async function unsure(save: Saving): Promise<boolean> {
  const { operation, then } = props
  if (!await save.over(null)) return false
  if (!left) emit('done')
  tell(`${operation} ended well after all.`, { on: awayFrom(props.level, namesNothing(`${operation} ended well after all.`)) })
  await then?.()
  return true
}
const ended = ({ ended: over }: Started) => over
/** The call of `id` goes on, whatever the box does: one that stays waits for its end. */
async function starts(id: string, save: Saving | null, one: Sent): Promise<Goes> {
  const { level, operation, then, said, see, stays } = props // the box is gone when it ends
  const keeper = props.draft?.keeper ?? null
  const over = props.keeps?.sent?.()
  emit('begun')
  if (one.isHere()) refused.value = []
  const goes = async (): Promise<Goes> => {
    see?.({ operation, ended: false, run_id: null, warnings: [] })
    let now: Started
    try {
      now = await follow(level, id, ended, see)
    } catch (error) {
      return { came: false, after() {
        tellFailure(failureOf(error))
        void save?.over(null)
        see?.(null)
        return then?.()
      } }
    }
    const why = failureIn(now)
    return { came: !why, async after() {
      void save?.over(!why)
      if (!why) over?.()
      // what was refused is said where it can be put right
      if (why && stays && one.where === 'here' && !left) refused.value = now.errors?.length ? now.errors : [{ ...why, message: why.message, field: null }]
      else say(now, { level, operation, then, said, more: one.where === 'kept' ? KEPT : '', undo: !why && save && keeper ? savedUndo(keeper, save.text, now, () => then?.()) : undefined })
      see?.(null)
      await then?.(now)
      if (!why) await goesOn()
    } }
  }
  if (stays) return await goes()
  return { came: true, async after() {
    tell(`Started ${operation}.`, { on: awayFrom(props.level, namesNothing(`${operation} was started.`)) })
    const { after } = await goes()
    await after?.()
  } }
}
type Of = Pick<typeof props, 'level' | 'operation' | 'then' | 'said'> & { undo?: Undo; more?: typeof KEPT | '' }
function say(now: Started, { level, operation, then, said, more: again, undo = takenBack(level, now, () => { void then?.() }) }: Of): void {
  const { run_id: run, report } = now
  const act = run ? nextAct('Open its run', () => router.push(pageIn(level, 'runs', run))) : undefined
  const error = failureIn(now)
  if (error) return tellFailure({ code: error.code, hint: [error.hint, again].filter(Boolean).join(' ') || null, message: error.code === 'CALL_STOPPED' ? error.message : `${operation} failed: ${error.message}` }, act, failedFrom(level, namesNothing(`${operation} failed.`), again))
  const well = report && said ? said(report) : `${operation} ended well.`
  if (undo.undoable) return changed(operation === 'storage.trash' ? `Moved it to the trash (${operation}).` : well, undo, { act, warnings: now.warnings })
  const [warning, ...more] = now.warnings
  if (warning) return tellFailure({ ...warning, message: `${operation} ended, and says: ${warning.message}${more.length ? ` (and ${more.length} more: its run has them all)` : ''}` }, act, awayFrom(level, namesNothing(`${operation} ended, and says something besides.`), 'Its run has that.'))
  tell(well, { act, on: awayFrom(level, namesNothing(`${operation} ended well.`)) })
}
</script>

<template>
  <FormBox v-if="form && (!draft || draft.isKnown)" :title="visible(title ?? form.name)" @cancel="emit('done')">
    <p>{{ visible(form.help) }}</p>
    <slot :typed="typed" />
    <DraftLine v-if="draft" :draft="draft" opens="" open alone @gone="first()?.focus()" />
    <div v-if="waits" class="row ends"><KeyButton act="cancel" @press="emit('done')">Cancel</KeyButton></div>
    <div v-else ref="box">
      <RunForm
        :key="which" :level="level" :form="form" :at="['commands', operation, 'start']" :filled="draft ? opened : filled" :sent="sent" :undone="undone" :shown="shown" :does="does" :fixed="fixed" :edits="edits" :follows="follows" :keeps="keeping" :wrong="wrong" in-box :title="title ?? form.name" :starts="starts"
        @cancel="emit('done')" @typed="typed = $event"
      >
        <template v-if="$slots.typed" #command="{ typed: now }"><slot name="typed" :typed="now()" /></template>
      </RunForm>
    </div>
    <div v-if="draft?.keeper" class="row">
      <span class="muted small grow"><KeptLine v-if="draft.text" :state="draft.keeper.state" esc /><template v-else>Esc keeps what you typed, and closes this.</template></span>
      <KeyButton v-if="draft.text" act="discard" small @press="discard">Discard</KeyButton>
    </div>
    <ErrorBox v-for="(issue, at) in besides" :key="at" :issue="issue" />
  </FormBox>
</template>
