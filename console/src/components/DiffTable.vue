<script setup lang="ts">
// What changed between two texts, line by line, each with its number in both.
import { computed } from 'vue'
import { diffLines, MOST_LINES } from '../diff'
import { number } from '../text'

const props = defineProps<{
  diff: string
  /** What the two texts are, for who can't see the colours. */
  label: string
  /** Whether to say how each line ends: when that is all that changed. */
  endings?: boolean
}>()
const shown = computed(() => diffLines(props.diff))
const SAID = { '+': 'added', '-': 'removed', ' ': '' }
</script>

<template>
  <div class="diff-box" role="region" :aria-label="label" tabindex="0">
    <table class="changes" :aria-label="label">
      <thead class="hidden"><tr><th scope="col">Line before</th><th scope="col">Line after</th><th scope="col">Change</th><th scope="col">Text</th></tr></thead>
      <tbody>
        <template v-for="(line, at) in shown.lines" :key="at">
          <tr v-if="line.sign === '@' && at" class="changes-gap"><td colspan="4">lines that did not change</td></tr>
          <tr v-else-if="line.sign !== '@'" :class="{ 'is-added': line.sign === '+', 'is-removed': line.sign === '-' }">
            <td class="changes-at">{{ line.was }}</td>
            <td class="changes-at">{{ line.now }}</td>
            <td class="changes-sign"><span aria-hidden="true">{{ line.sign === '-' ? '−' : line.sign }}</span><span class="hidden">{{ SAID[line.sign] }}</span></td>
            <td class="changes-text">{{ line.text }}<span v-if="line.end === 'no newline' || (line.end && endings)" class="diff-end">{{ line.end }}</span></td>
          </tr>
        </template>
      </tbody>
    </table>
  </div>
  <p v-if="shown.more" class="muted small">These are the first {{ number(MOST_LINES) }} lines; {{ number(shown.more) }} more changed.</p>
</template>
