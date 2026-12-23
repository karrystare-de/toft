<script setup lang="ts">
// The unticked lines of the last log: the reader says which go into today's, or leaves them all.
// Each is picked to begin with, and nothing is carried over before a button is pressed.
import { computed, ref } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import { many } from '../tasks/tasks'
import type { LogLine, Offer } from './shapes'

const props = defineProps<{ offer: Offer; from: string; stopped: string | null }>()
const emit = defineEmits<{ carry: [lines: number[]]; leave: [] }>()

/** What a line is, however its log changes above it meanwhile: its words and those it is under. */
const nameOf = ({ text, under }: LogLine): string =>
  JSON.stringify([text, props.offer.lines.find(({ line }) => line === under)?.text])
const notPicked = ref<string[]>([])
const isPicked = (line: LogLine): boolean => !notPicked.value.includes(nameOf(line))
function toggle(line: LogLine): void {
  const name = nameOf(line)
  notPicked.value = isPicked(line) ? [...notPicked.value, name] : notPicked.value.filter((one) => one !== name)
}
const picked = computed(() => props.offer.lines.filter(isPicked).map(({ line }) => line))
</script>

<template>
  <section class="carry" aria-label="Lines to carry over">
    <b>{{ many(offer.lines.length + offer.more, 'unticked line') }} in your last log, {{ from }}</b>
    <label v-for="line in offer.lines" :key="line.line" :class="{ under: line.under }">
      <input type="checkbox" :checked="isPicked(line)" @change="toggle(line)">
      <span>{{ visible(line.text) }}</span>
    </label>
    <span v-if="offer.more" class="muted small">The other {{ offer.more }} are offered after these.</span>
    <div class="row">
      <KeyButton keys="Alt+C" look="main" :unavailable="stopped ?? (picked.length ? null : 'Tick a line first')" @press="emit('carry', picked)">Carry over to today’s plan</KeyButton>
      <KeyButton keys="Alt+L" :unavailable="stopped" @press="emit('leave')">Leave them</KeyButton>
    </div>
  </section>
</template>
