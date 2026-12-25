<script setup lang="ts">
// The start of a text, as text whatever it is, and more of it with each press.
import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { type Failure, failureOf, get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import type { Lines } from './shapes'

const [FIRST, MORE] = [24, 200] // lines
const props = defineProps<{ level: string; id: string }>()
const emit = defineEmits<{ said: [string] }>()
const found = shallowRef<Lines | null>(null)
const failure = shallowRef<Failure | null>(null)
const limit = ref(FIRST)
const leaving = new AbortController()
onBeforeUnmount(() => { leaving.abort() })
const lines = computed(() => found.value?.lines.slice(0, limit.value) ?? [])
function say(): void {
  const { lines: all = [], whole } = found.value ?? {}
  if (whole && all.length === 1) return emit('said', 'One line')
  emit('said', all.length ? `Lines 1 to ${lines.value.length.toLocaleString('en-US')}${whole ? ` of ${all.length.toLocaleString('en-US')}` : ''}` : 'It is empty')
}
void get<Lines>(inLevel(props.level, 'library', props.id, 'text'), {}, leaving.signal)
  .then((answer) => { found.value = answer; say() })
  .catch((error: unknown) => { if (!leaving.signal.aborted) failure.value = failureOf(error) })
const all = computed(() => limit.value >= (found.value?.lines.length ?? 0))
function more(): void {
  limit.value += MORE
  say()
}
</script>

<template>
  <ErrorBox v-if="failure" :issue="failure" />
  <p v-else-if="!found" class="muted file-lines">Reading its start…</p>
  <div v-else class="file-lines">
    <ol v-if="lines.length">
      <li v-for="(line, at) in lines" :key="at">{{ visible(line) }}</li>
    </ol>
    <div class="row muted small">
      <KeyButton v-if="!all" act="showMore" small @press="more">Show more</KeyButton>
      <template v-else>
        <span>{{ !lines.length ? 'There is nothing in it.' : found.whole ? 'That is all of it.' : 'The preview stops here. Download it for the rest.' }}</span>
      </template>
      <span v-if="found.cut">{{ found.cut === 1 ? 'A line was too long to show whole' : `${found.cut} lines were too long to show whole` }}: the end of {{ found.cut === 1 ? 'it' : 'each' }} is left out.</span>
      <span v-if="!found.sure">It does not say how its letters are written; this is it as {{ visible(found.encoding) }}.</span>
    </div>
  </div>
</template>
