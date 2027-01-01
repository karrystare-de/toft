<script setup lang="ts">
// A line of Pinned or of Recent in the menu: a link, and a button beside it that the mouse finds, for what
// `Alt+.` does with the line that has the focus.
import { computed } from 'vue'
import KeptLink from '../components/KeptLink.vue'
import KeyButton from '../components/KeyButton.vue'
import LevelDot from '../components/LevelDot.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import type { Kept } from '../pages'
import { BY_DIGIT, calledIn, iconOf, isPersonals, keyOf, wordOf } from '../quicks'

/** `place`: of a pin, from 1. `here`: it is the page that is open. */
const props = defineProps<{ level: string; one: Kept; place?: number; here: boolean; moving?: boolean }>()
const emit = defineEmits<{ turn: [] }>()
const called = computed(() => calledIn(props.one))
const digit = computed(() => (props.place && props.place <= BY_DIGIT ? props.place : null))
const tip = computed(() => `${wordOf(props.one)}${digit.value ? `. G, then ${digit.value}` : ''}`)
</script>

<template>
  <div class="quick-line" :class="{ 'is-gone': one.gone, 'is-moving': moving }" :data-quick="keyOf(one)" :data-list="place ? 'Pinned' : 'Recent'">
    <KeptLink :level="level" :one="one" class="nav" draggable="false" :title="tip" :aria-current="here ? 'page' : undefined">
      <ShapeIcon :shape="iconOf(one)" /><span class="nav-label">{{ called }}</span>
      <LevelDot v-if="isPersonals(one)" personal said />
      <span v-if="one.gone" class="pill">gone</span>
      <span v-if="digit" class="go-key" aria-hidden="true">{{ digit }}</span>
    </KeptLink>
    <KeyButton in-row="pin" look="icon" small class="quick-act" tabindex="-1" :label="place ? `Take the pin of ${called} off` : `Pin ${called}`" @press="emit('turn')">
      <ShapeIcon :shape="place ? 'close' : 'pin'" />
    </KeyButton>
  </div>
</template>
