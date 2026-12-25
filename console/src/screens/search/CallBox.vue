<script setup lang="ts">
// An operation's own form over a page, with what the page knows filled in: a page never has a
// second form of what an operation takes. The call goes on without the box: a notice says how it
// ended, with Undo when it can be taken back, and `then` shows what there is now, wherever the
// reader is by then: after the call, with how it ended, and after an Undo. What a page shows
// above the form, such as what the call would do, is in the slot; `waits` holds the form back until
// that is there.
import { nextTick, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { failureOf, get, inLevel, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn } from '../../levels'
import { changed, tell, tellFailure } from '../../notices'
import { visible } from '../../text'
import type { Form, Started, Values } from './form'
import type { Left } from './left'
import RunForm from './RunForm.vue'
import { follow, make, failureIn } from './started'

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
  /** The box stays until the call ended: what was typed is still there when it was refused. */
  stays?: boolean
  /** What its button says, for `Run`. */
  act?: string
  /** What is filled in is what the slot is about: it does not show, and can't be changed. */
  fixed?: boolean
  /** What is filled in is what there is: only what is changed goes with the call. */
  edits?: boolean
  /** What was done, in words, made of the call's report; and what takes it back, when the page knows
   * better than the report. */
  said?: (report: Record<string, unknown>) => string
  undo?: (now: Started) => (() => Promise<unknown>) | null
  /** Told how the call goes, from its start until it has ended (null). */
  see?: (now: Started | null) => void
}>()
/** `begun`: a call was started. `done`: the box can go, whether one was or not. */
const emit = defineEmits<{ begun: []; done: [] }>()
const router = useRouter()
const form = shallowRef<Form | null>(null)
onMounted(async () => {
  try {
    form.value = await get<Form>(inLevel(props.level, 'commands', props.operation))
  } catch (error) {
    tellFailure(failureOf(error))
    emit('done')
  }
})
const box = useTemplateRef('box')
watch(() => props.waits, async () => { // the form came: its first field has the keyboard
  await nextTick()
  const all = box.value?.querySelector<HTMLElement>('.run-form :is(input, textarea, select):not([disabled])')
  ;(all ?? box.value?.querySelector<HTMLElement>('.run-form button'))?.focus()
})

const going = ref(false) // the call of a box that stays
const refused = shallowRef<Started['errors']>([])
let left = false
onBeforeUnmount(() => { left = true })

const ended = ({ ended: over }: Started) => over
async function started(id: string): Promise<void> {
  const { level, operation, then, said, undo, see, stays } = props // the box is gone when it ends
  emit('begun')
  if (stays) {
    going.value = true
    refused.value = []
  } else {
    emit('done')
    tell(`Started ${operation}.`)
  }
  let now: Started | undefined
  see?.({ operation, ended: false, run_id: null, warnings: [] })
  try {
    now = await follow(level, id, ended, see)
    const why = failureIn(now)
    if (stays && !left && why) refused.value = now.errors?.length ? now.errors : [{ ...why, message: why.message, field: null }]
    if (!refused.value?.length) {
      if (stays) emit('done')
      say(now, { level, operation, then, said, undo })
    }
  } catch (error) {
    tellFailure(failureOf(error))
  }
  going.value = false
  see?.(null)
  await then?.(now)
}
type Of = Pick<typeof props, 'level' | 'operation' | 'then' | 'said' | 'undo'>
function say(now: Started, { level, operation, then, said, undo: takeBack }: Of): void {
  const { run_id: run, report } = now
  const act = run ? { label: 'Open its run', run: () => router.push(pageIn(level, 'runs', run)) } : undefined
  const error = failureIn(now)
  if (error) return tellFailure({ code: error.code, hint: error.hint, message: error.code === 'CALL_STOPPED' ? error.message : `${operation} failed: ${error.message}` }, act)
  const undo = takeBack?.(now) ?? undoOf(now, level)
  const well = report && said ? said(report) : `${operation} ended well.`
  if (undo) return changed(operation === 'storage.trash' ? `Moved it to the trash (${operation}).` : well, () => undo().finally(() => { void then?.() }), act, now.warnings)
  const [warning, ...more] = now.warnings
  if (warning) return tellFailure({ ...warning, message: `${operation} ended, and says: ${warning.message}${more.length ? ` (and ${more.length} more: its run has them all)` : ''}` }, act)
  tell(well, { act })
}
/** What takes the call back, when it can be: its report says which run is undone, as every change
 * of the console does, or what waits in the trash. */
function undoOf({ operation, report }: Started, level: string): (() => Promise<unknown>) | null {
  if (report?.undo) return () => post(inLevel(level, 'changes', String(report.undo), 'undo'))
  return operation === 'storage.trash' && report?.trash_id ? () => make(level, 'storage.restore', { trash_id: String(report.trash_id) }) : null
}
</script>

<template>
  <FormBox v-if="form" :title="visible(title ?? form.name)" @cancel="emit('done')">
    <p>{{ visible(form.help) }}</p>
    <slot />
    <div v-if="waits" class="row ends"><KeyButton keys="Escape" @press="emit('done')">Cancel</KeyButton></div>
    <div v-else ref="box">
      <RunForm
        :level="level" :form="form" :at="['commands', operation, 'start']" :filled="filled" :sent="sent" :undone="undone" :shown="shown" :act="act" :fixed="fixed" :edits="edits" :keeps="keeps" in-box :waits="going"
        @started="started" @cancel="emit('done')"
      />
    </div>
    <ErrorBox v-for="(issue, at) in refused" :key="at" :issue="issue" />
  </FormBox>
</template>
