<script setup lang="ts">
// What to tell others, to be copied: lines under Done, In progress, Waiting and Next, and each may be left
// out first. It is asked once, as the box opens: what is copied is what stands here, whatever is done since.
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { type Failure, failureOf, get, type Issue, warningsOf } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import WarningList from '../../components/WarningList.vue'
import { copyText } from '../../copy'
import { shortDay } from '../../days'
import { attempt, NAMES_NOTHING, tell } from '../../notices'
import { many, visible } from '../../text'
import type { Update } from './shapes'
import { HEADS, updateOf } from './update'

const props = defineProps<{ /** Where it is asked for. */ path: string }>()
const emit = defineEmits<{ close: [] }>()
const told = shallowRef<{ day: string; update: Update; not_whole?: string[] } | null>(null)
const [failure, warnings] = [shallowRef<Failure | null>(null), shallowRef<Issue[]>([])]
const asks = new AbortController()
onBeforeUnmount(() => asks.abort())
void get<NonNullable<typeof told.value>>(props.path, {}, asks.signal).then((answer) => {
  told.value = answer
  warnings.value = warningsOf(asks.signal)
}).catch((error: unknown) => { if (!asks.signal.aborted) failure.value = failureOf(error) })

/** The days that it is of, in words. */
const days = computed(() => {
  const { day = '', update: { first = '', last = '', due_by: by = '' } = {} } = told.value ?? {}
  return { done: last < day ? `from ${shortDay(first, day)} to ${shortDay(last, day)}` : `since ${shortDay(first, day)}`, next: `by ${shortDay(by, day)}` }
})
const heads = computed(() => HEADS.map(([key, title]) => ({ key, title, lines: told.value?.update[key] ?? [] })).filter(({ lines }) => lines.length))
const out = ref(new Set<string>()) // those that are left out
function toggle(id: string): void {
  if (!out.value.delete(id)) out.value.add(id)
}
const has = (id: string) => !out.value.has(id)
const count = computed(() => heads.value.reduce((n, { lines }) => n + lines.filter(({ id }) => has(id)).length, 0))
const unavailable = computed(() => (!told.value ? 'There is nothing to copy yet' : count.value ? null : heads.value.length ? 'Every line is left out' : 'There is nothing to tell'))
async function copy(): Promise<void> {
  const { value: is } = told
  if (is && await attempt(() => copyText(updateOf(is.update, has), 'the update', 'Allow the clipboard for this address in the browser, and copy it again.'))) {
    tell(`Copied ${many(count.value, 'line')} as an update.`, { on: NAMES_NOTHING })
    emit('close')
  }
}
</script>

<template>
  <FormBox title="Copy as update" @cancel="emit('close')">
    <ErrorBox v-if="failure" :issue="failure" />
    <p v-else-if="!told" class="muted small">Asking for the tasks…</p>
    <template v-else>
      <WarningList :warnings="warnings" />
      <p v-if="told.not_whole" class="day-old small">Not all of it could be read: there may be more.</p>
      <p v-if="heads.length" class="muted small">What got done {{ days.done }}, and what is due {{ days.next }}. Untick what they need not know.</p>
      <p v-else-if="!told.not_whole" class="muted">Nothing got done {{ days.done }}, and nothing is in progress, waits for somebody or is due {{ days.next }}.</p>
      <div v-for="{ key, title, lines } in heads" :key="key" class="choices" role="group" :aria-label="title">
        <div class="choices-name">{{ title }}</div>
        <label v-for="{ id, title: said } in lines" :key="id" class="choice ticked">
          <input type="checkbox" :checked="has(id)" @change="toggle(id)">
          <span class="choice-label grow">{{ visible(said) }}</span>
        </label>
      </div>
    </template>
    <div class="row end">
      <KeyButton act="cancel" @press="emit('close')">Close</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="unavailable" @press="copy">Copy {{ many(count, 'line') }}</KeyButton>
    </div>
  </FormBox>
</template>
