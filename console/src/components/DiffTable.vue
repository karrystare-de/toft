<script setup lang="ts">
// What changed between two texts, line by line, each with its number in both.
import { computed } from 'vue'
import { hunksOf } from '../diff'
import { visible } from '../text'

const props = defineProps<{
  diff: string
  /** What the two texts are, for who can't see the colours. */
  label: string
}>()
const hunks = computed(() => hunksOf(props.diff))
const SAID = { '+': 'added', '-': 'removed', ' ': '' }
</script>

<template>
  <div class="diff-box" role="region" :aria-label="label" tabindex="0">
    <table class="changes">
      <thead class="hidden"><tr><th scope="col">Line before</th><th scope="col">Line after</th><th scope="col">Change</th><th scope="col">Text</th></tr></thead>
      <tbody v-for="(hunk, at) in hunks" :key="at">
        <tr v-if="at" class="changes-gap"><td colspan="4">lines that did not change</td></tr>
        <tr v-for="line in hunk" :key="`${line.was} ${line.now}`" :class="{ 'is-added': line.sign === '+', 'is-removed': line.sign === '-' }">
          <td class="changes-at">{{ line.was }}</td>
          <td class="changes-at">{{ line.now }}</td>
          <td class="changes-sign"><span aria-hidden="true">{{ line.sign === '-' ? '−' : line.sign }}</span><span class="hidden">{{ SAID[line.sign] }}</span></td>
          <td class="changes-text">{{ visible(line.text) }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
