<script setup lang="ts">
// What an operation would do, as its dry run says it, before it does that: Esc leaves everything as
// it is, Enter does it. One that can't be taken back asks once more, by another key.
import { nextTick, onMounted, ref, shallowRef, useTemplateRef } from 'vue'
import { type Failure, failureOf } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import WarningList from '../../components/WarningList.vue'
import { visible } from '../../text'
import type { Calls, Ended } from './calls'

const props = defineProps<{
  calls: Calls; operation: string; params: Record<string, unknown>
  title: string; keep: string; does: string; danger?: boolean
  /** What it is in the page's list of calls. */
  says: string
  /** Why there is nothing to do, by what the dry run said; null when there is something. */
  nothing?: (report: Record<string, unknown>) => string | null
}>()
const emit = defineEmits<{ done: [] }>()
defineSlots<{ default?: () => unknown; would?: (of: { report: Record<string, unknown> }) => unknown }>()
const would = shallowRef<Ended | null>(null)
const failure = shallowRef<Failure | null>(null)
const box = useTemplateRef('box')
onMounted(async () => {
  try {
    would.value = await props.calls.look(props.operation, props.params)
  } catch (error) {
    failure.value = failureOf(error)
  }
})
const none = () => (would.value ? props.nothing?.(would.value.report ?? {}) ?? null : null)

const beginning = ref(false)
/** What it still asks, after the first press said yes to what it asks first. */
const asks = ref<string[]>([])
async function begin(): Promise<void> {
  if (beginning.value) return
  beginning.value = true
  const again = asks.value.length > 0
  let more = await props.calls.begin(props.operation, props.params, props.says, asks.value)
  // the press was the answer to the one sentence that an operation of danger asks itself: the box says
  // the same in its own words. Whatever else the server asks (that it is production, say) shows first
  if (props.danger && more.length === 1 && !again) more = await props.calls.begin(props.operation, props.params, props.says, more)
  beginning.value = false
  if (!more.length) return emit('done')
  asks.value = more
  await nextTick()
  box.value?.focus()
}
</script>

<template>
  <FormBox :title="visible(title)" @cancel="emit('done')">
    <slot />
    <div ref="box" class="stack" tabindex="-1" role="group" :aria-label="`What it would do`">
      <ErrorBox v-if="failure" :issue="failure" />
      <p v-else-if="!would" class="muted" role="status">Asking what it would do…</p>
      <template v-else>
        <p v-if="none()">{{ none() }}</p>
        <slot v-else name="would" :report="would.report ?? {}" />
        <WarningList :warnings="would.warnings" />
        <p v-for="sentence in asks" :key="sentence" role="alert"><b>{{ visible(sentence) }}</b></p>
      </template>
    </div>
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('done')">{{ failure || none() ? 'Close' : keep }}</KeyButton>
      <KeyButton
        v-if="would && !none()" :key="asks.length ? 'again' : 'first'" :act="asks.length ? 'yes' : 'confirm'" :look="danger ? 'danger-main' : 'main'"
        :unavailable="beginning ? 'It is being started' : calls.busy(operation)" @press="begin"
      >
        {{ asks.length ? `Yes, ${does.toLowerCase()}` : does }}
      </KeyButton>
    </div>
  </FormBox>
</template>
