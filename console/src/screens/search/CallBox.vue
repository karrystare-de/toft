<script setup lang="ts">
// An operation's own form over a page, with what the page knows filled in: a page never has a
// second form of what an operation takes. The call goes on without the box: a notice says how it
// ended, with Undo when it can be taken back, and `then` shows what there is now, wherever the
// reader is by then: after the call, with how it ended, and after an Undo.
import { onMounted, shallowRef } from 'vue'
import { useRouter } from 'vue-router'
import { Failure, failureOf, get, inLevel, post } from '../../api'
import FormBox from '../../components/FormBox.vue'
import { pageIn } from '../../levels'
import { changed, tell, tellFailure } from '../../notices'
import { follow } from '../../started'
import { visible } from '../../text'
import type { Begun, Form, Started, Values } from './form'
import RunForm from './RunForm.vue'

const props = defineProps<{
  level: string; operation: string; filled: Values; then?: (ended?: Started) => unknown
  /** The optional params that show at once; the others wait under Options. */
  shown?: string[]
  /** What was done, in words, made of the call's report. */
  said?: (report: Record<string, unknown>) => string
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

const endOf = (level: string, id: string) => follow<Started>(inLevel(level, 'started', id), ({ ended }) => ended)
async function started(id: string): Promise<void> {
  const { level, operation, then, said } = props // the box is gone when it ends
  emit('begun')
  emit('done')
  tell(`Started ${operation}.`)
  let now: Started | undefined
  try {
    now = await endOf(level, id)
    say(now, level, operation, then, said)
  } catch (error) {
    tellFailure(failureOf(error))
  }
  await then?.(now)
}
function say(now: Started, level: string, operation: string, then?: () => unknown, said?: typeof props.said): void {
  const { run_id: run, report } = now
  const well = report && said ? said(report) : `${operation} ended well.`
  const act = run ? { label: 'Open its run', run: () => router.push(pageIn(level, 'runs', run)) } : undefined
  const [error] = now.errors ?? []
  if (error) return tellFailure({ ...error, message: `${operation} failed: ${error.message}` }, act)
  const undo = undoOf(now, level)
  if (undo) return changed(operation === 'storage.trash' ? `Moved it to the trash (${operation}).` : well, () => undo().finally(() => { void then?.() }), act, now.warnings)
  const [warning] = now.warnings
  if (warning) return tellFailure({ ...warning, message: `${operation} ended, and says: ${warning.message}` }, act)
  tell(well, { act })
}
/** What takes the call back, when it can be: its report says which run is undone, as every change
 * of the console does, or what waits in the trash. */
function undoOf({ operation, report }: Started, level: string): (() => Promise<unknown>) | null {
  if (report?.undo) return () => post(inLevel(level, 'changes', String(report.undo), 'undo'))
  return operation === 'storage.trash' && report?.trash_id ? () => restore(level, String(report.trash_id)) : null
}
async function restore(level: string, trashId: string): Promise<void> {
  const body = { params: { trash_id: trashId }, once: crypto.randomUUID() }
  const { started: id } = await post<Begun>(inLevel(level, 'commands', 'storage.restore', 'start'), body)
  const [error] = id ? (await endOf(level, id)).errors ?? [] : []
  if (error) throw new Failure(error)
}
</script>

<template>
  <FormBox v-if="form" :title="visible(form.name)" @cancel="emit('done')">
    <p>{{ visible(form.help) }}</p>
    <RunForm :level="level" :form="form" :at="['commands', operation, 'start']" :filled="filled" :shown="shown" in-box @started="started" @cancel="emit('done')" />
  </FormBox>
</template>
