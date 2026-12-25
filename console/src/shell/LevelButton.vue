<script setup lang="ts">
// A level to go to: its sign, its name in its colour, and the key that its number is, while there is
// one. `null` is Global.
import { computed } from 'vue'
import { type Act, LEVELS } from '../acts'
import KeyButton from '../components/KeyButton.vue'
import LevelSquare from '../components/LevelSquare.vue'
import { labelOf, type Level } from '../levels'
import { visible } from '../text'
import { toneOf } from '../tones'

/** `inRow`: beside the others in the header, where its key shows in a tip. */
const props = defineProps<{ of: Level | null; current: boolean; inRow?: boolean }>()
const emit = defineEmits<{ go: [level: string | null] }>()
const act = computed<Act | undefined>(() => (props.of ? LEVELS[props.of.number - 1] : 'global'))
</script>

<template>
  <KeyButton
    v-bind="act ? { act: act } : { alike: true }" look="segment" class="level-pick" :class="toneOf(of)" :tip="inRow && !!act"
    :current="current" @press="emit('go', of?.name ?? null)"
  >
    <LevelSquare :of="of" /><span class="level-name">{{ of ? visible(labelOf(of.name)) : 'Global' }}</span>{{ ' ' }}<slot />
  </KeyButton>
</template>
