<script setup lang="ts">
// What changed from one version of a document to another: only the lines that did.
import { computed, shallowRef } from 'vue'
import { get, inLevel, warningsIn } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import WarningList from '../../components/WarningList.vue'
import { diffLines, MOST_LINES } from '../../diff'
import { usePoll } from '../../poll'
import { number } from '../../text'
import type { Diff } from './shapes'

const props = defineProps<{ level: string; id: string; a: number; b: number }>()
const diff = shallowRef<Diff | null>(null)
const { failure } = usePoll<Diff>({
  ask: (signal) => get(inLevel(props.level, 'documents', props.id, 'diff'), { a: props.a, b: props.b, context: 0 }, signal),
  got: (answer) => { diff.value = answer },
  every: () => null,
  own: 'all',
})
const shown = computed(() => diffLines(diff.value?.diff ?? ''))
const warnings = computed(() => warningsIn(diff.value))
const isEndings = computed(() => warnings.value.some(({ code }) => code === 'LINE_ENDINGS_ONLY'))
const SAID = { '+': 'added', '-': 'removed' }
</script>

<template>
  <ErrorBox v-if="failure" :issue="failure" />
  <p v-else-if="!diff" class="muted">Comparing them…</p>
  <template v-else>
    <div class="row">
      <span class="diff-count is-added">+{{ diff.added }}<span class="hidden"> lines added</span></span>
      <span class="diff-count is-removed">−{{ diff.removed }}<span class="hidden"> lines removed</span></span>
      <span v-if="diff.coarse" class="muted small">Some of these lines did not change: the texts are too long to compare closer.</span>
    </div>
    <WarningList v-if="warnings.length" :warnings="warnings" />
    <p v-if="!shown.lines.length" class="muted">The two are the same, to the letter.</p>
    <div v-else class="diff" role="region" aria-label="The lines that changed" tabindex="0">
      <template v-for="(line, at) in shown.lines" :key="at">
        <div v-if="line.sign === '@'" class="diff-at">{{ line.text }}</div>
        <div v-else-if="line.sign !== ' '" class="diff-line" :class="line.sign === '+' ? 'is-added' : 'is-removed'">
          <span aria-hidden="true">{{ line.sign === '+' ? '+' : '−' }}</span>
          <span><span class="hidden">{{ SAID[line.sign] }}: </span>{{ line.text }}<span v-if="line.end === 'no newline' || (line.end && isEndings)" class="diff-end">{{ line.end }}</span></span>
        </div>
      </template>
    </div>
    <p v-if="shown.more" class="muted small">
      The first {{ number(MOST_LINES) }} lines; {{ number(shown.more) }} more changed. All of them:
      <TypedCommand :command="`--tenant ${level} docs diff ${id} ${a} ${b}`" />
    </p>
  </template>
</template>
