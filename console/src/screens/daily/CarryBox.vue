<script setup lang="ts">
// The unticked lines of the last log: the reader says which go into today's, or leaves them all.
// Each is picked to begin with, and nothing is carried over before a button is pressed.
import { computed, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import { many } from '../tasks/tasks'
import type { LogLine, Offer } from './shapes'

const props = defineProps<{ offer: Offer; from: string; stopped: string | null }>()
const emit = defineEmits<{ carry: [lines: number[]]; leave: [] }>()

const notPicked = ref<string[]>([]) // by their keys, as their log may change before them meanwhile
const isPicked = ({ key }: LogLine): boolean => !notPicked.value.includes(key)
function toggle({ key }: LogLine): void {
  notPicked.value = notPicked.value.includes(key) ? notPicked.value.filter((one) => one !== key) : [...notPicked.value, key]
}
/** What tells a line from another that says the same, and how often the log says it. */
function besides({ line, text, times }: LogLine): string {
  if (times > 1) return `${times} times`
  return props.offer.lines.some((one) => one.line !== line && one.text === text) ? `line ${line}` : ''
}
const carryButton = useTemplateRef('carryButton')
defineExpose({ focus: () => carryButton.value?.focus() })
const picked = computed(() => props.offer.lines.filter(isPicked).map(({ line }) => line))
</script>

<template>
  <section class="carry" aria-label="Lines to carry over">
    <b>{{ many(offer.lines.length + offer.more, 'unticked line') }} in your last log, {{ from }}</b>
    <label v-for="line in offer.lines" :key="line.line" :class="{ under: line.under }">
      <input type="checkbox" :checked="isPicked(line)" @change="toggle(line)">
      <span>{{ visible(line.text) }} <span v-if="besides(line)" class="muted small">{{ besides(line) }}</span></span>
    </label>
    <span v-if="offer.more" class="muted small">The other {{ offer.more }} are not listed: once these went over, Look again lists them.</span>
    <div class="row">
      <KeyButton ref="carryButton" act="carry" look="main" :unavailable="stopped ?? (picked.length ? null : 'Tick a line first')" @press="emit('carry', picked)">Carry over to today’s plan</KeyButton>
      <KeyButton act="leaveThem" :unavailable="stopped" @press="emit('leave')">Leave them</KeyButton>
    </div>
  </section>
</template>
