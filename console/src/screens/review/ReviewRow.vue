<script setup lang="ts">
// One thing of the queue: what it is, why it is there, and what puts it in order. Every key that does
// something to it is its own row's (`rows.ts`), so none can reach another one. The slot `end` is for the
// button of its page that every row has.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { openIn } from '../artifacts/address'
import { a } from '../inbox/sorting'
import { linked, momentOf, type Row, whatIs, whenOf } from './queue'
import type { Question } from './shapes'

const props = defineProps<{
  level: string; row: Row
  /** Why nothing of it can be changed. */
  fixed: string | null
  making: string | null
  /** Whether its form is open, which stands in the other slot. */
  open: boolean
}>()
const emit = defineEmits<{ sort: []; use: []; right: []; tick: [question: Question] }>()

const stopped = computed(() => props.fixed ?? props.making)
const suggested = computed(() => {
  if (props.row.why !== 'unsorted' || props.open) return null
  const { suggested: as, kind, initiative } = props.row.capture
  return as && `${as === kind ? 'keep it ' : ''}${a(as)}${initiative ? `, in ${visible(initiative)}` : ''}`
})
const more = computed(() => (props.row.why === 'questions' ? props.row.asks.open - props.row.asks.questions.length : 0))
</script>

<template>
  <li :data-row="row.id" :class="{ open }">
    <div class="queued" data-del="row">
      <span class="pill">{{ whatIs(row) }}</span>
      <div class="stack tight grow">
        <div>
          <RouterLink class="strong" :to="openIn(level, { id: row.id, type: row.type, name: row.name, kind: row.kind, status: 'active' })">{{ visible(row.name) }}</RouterLink>{{ ' ' }}
          <span class="muted small" :title="wholeMoment(momentOf(row))">{{ whenOf(row) }}</span>
        </div>
        <div v-if="suggested" class="row tight small">
          <span><span class="muted">Suggested:</span> {{ suggested }}</span>
          <KeyButton alike small :unavailable="stopped" @press="emit('use')">Use it<span class="hidden"> for {{ visible(row.name) }}</span></KeyButton>
        </div>
        <template v-if="row.why === 'questions'">
          <label v-for="(question, at) in row.asks.questions" :key="question.key" class="check question">
            <input
              type="checkbox" :checked="false" :disabled="!!fixed" :title="fixed ?? 'It is answered'" :data-question="question.key"
              :data-space="at ? undefined : 'To its first question'" @click.prevent="emit('tick', question)"
            >
            <span>{{ visible(question.question) }}<span v-if="question.more" class="muted small more">{{ visible(question.more) }}</span></span>
          </label>
          <span v-if="more" class="muted small">And {{ more.toLocaleString('en') }} more in the document.</span>
        </template>
        <span v-else-if="row.why === 'stale' && row.stale.links" class="small">{{ linked(row.stale) }}</span>
      </div>
      <div class="row tight">
        <KeyButton v-if="row.why === 'unsorted'" alike small data-space="Sort it" :aria-expanded="open" :unavailable="stopped" @press="emit('sort')">Sort…<span class="hidden">{{ ` ${visible(row.name)}` }}</span></KeyButton>
        <KeyButton v-if="row.why === 'stale'" alike small data-space="Say it is still right" :unavailable="stopped" @press="emit('right')">Still right<span class="hidden">{{ `: ${visible(row.name)}` }}</span></KeyButton>
        <slot name="end" />
      </div>
    </div>
    <slot />
  </li>
</template>
