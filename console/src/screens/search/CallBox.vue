<script setup lang="ts">
// An operation's own form over a page, with what the page knows filled in: a page never has a
// second form of what an operation takes. The call goes on without the box: a notice says how it
// ended, and `then` shows what there is now, wherever the reader is by then.
import { onMounted, shallowRef } from 'vue'
import { useRouter } from 'vue-router'
import { Failure, failureOf, get, inLevel, post } from '../../api'
import FormBox from '../../components/FormBox.vue'
import { pageIn } from '../../levels'
import { changed, tell, tellFailure } from '../../notices'
import { visible } from '../../text'
import type { Begun, Form, Started, Values } from './form'
import RunForm from './RunForm.vue'
import { follow } from './started'

const props = defineProps<{ level: string; operation: string; filled: Values; then?: () => unknown }>()
const emit = defineEmits<{ done: [] }>()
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

const ended = ({ ended: over }: Started) => over
async function started(id: string): Promise<void> {
  const { level, operation, then } = props // the box is gone when it ends
  emit('done')
  tell(`Started ${operation}.`)
  try {
    say(await follow(level, id, ended), level, operation, then)
  } catch (error) {
    tellFailure(failureOf(error))
  }
  await then?.()
}
function say(now: Started, level: string, operation: string, then?: () => unknown): void {
  const { run_id: run } = now
  const act = run ? { label: 'Open its run', run: () => router.push(pageIn(level, 'runs', run)) } : undefined
  const [error] = now.errors ?? []
  if (error) return tellFailure({ ...error, message: `${operation} failed: ${error.message}` }, act)
  const [warning] = now.warnings
  if (warning) return tellFailure({ ...warning, message: `${operation} ended, and says: ${warning.message}` }, act)
  const trashed = operation === 'storage.trash' && now.report?.trash_id
  if (trashed) return changed(`Moved it to the trash (${operation}).`, () => restore(level, String(trashed)).finally(then), act)
  tell(`${operation} ended well.`, { act })
}
async function restore(level: string, trashId: string): Promise<void> {
  const body = { params: { trash_id: trashId }, once: crypto.randomUUID() }
  const { started: id } = await post<Begun>(inLevel(level, 'commands', 'storage.restore', 'start'), body)
  const [error] = id ? (await follow(level, id, ended)).errors ?? [] : []
  if (error) throw new Failure(error)
}
</script>

<template>
  <FormBox v-if="form" :title="visible(form.name)" @cancel="emit('done')">
    <p>{{ visible(form.help) }}</p>
    <RunForm :level="level" :form="form" :at="['commands', operation, 'start']" :filled="filled" in-box @started="started" @cancel="emit('done')" />
  </FormBox>
</template>
