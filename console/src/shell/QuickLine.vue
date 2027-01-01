<script setup lang="ts">
// A line of Pinned or of Recent in the menu: a link, and a button beside it that the mouse finds, for what
// `Alt+.` does with the line that has the focus.
import { computed } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import LevelDot from '../components/LevelDot.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import type { Kept, Pin } from '../pages'
import { usePinning } from '../pinning'
import { BY_DIGIT, calledIn, iconOf, isPersonals, keyOf, wayTo, wordOf } from '../quicks'

/** `place`: of a pin, from 1. `here`: it is the page that is open. */
const props = defineProps<{ level: string; one: Kept; place?: number; here: boolean; moving?: boolean }>()
const emit = defineEmits<{ turn: [] }>()
const router = useRouter()
const { openGone } = usePinning(() => props.level)
const called = computed(() => calledIn(props.one))
const digit = computed(() => (props.place && props.place <= BY_DIGIT ? props.place : null))
const tip = computed(() => `${wordOf(props.one)}${digit.value ? `. G, then ${digit.value}` : ''}`)
/** The pin of what is gone leads nowhere. */
function go(event: MouseEvent, navigate: (event: MouseEvent) => unknown): void {
  if (!props.one.gone) return void navigate(event)
  event.preventDefault()
  openGone(props.one as Pin, router)
}
</script>

<template>
  <div class="quick-line" :class="{ 'is-gone': one.gone, 'is-moving': moving }" :data-quick="keyOf(one)" :data-list="place ? 'Pinned' : 'Recent'">
    <RouterLink v-slot="{ href, navigate }" :to="wayTo(level, one)" custom>
      <a class="nav" :href="href" draggable="false" :title="tip" :aria-current="here ? 'page' : undefined" @click="go($event, navigate)">
        <ShapeIcon :shape="iconOf(one)" /><span class="nav-label">{{ called }}</span>
        <LevelDot v-if="isPersonals(one)" personal said />
        <span v-if="one.gone" class="pill">gone</span>
        <span v-if="digit" class="go-key" aria-hidden="true">{{ digit }}</span>
      </a>
    </RouterLink>
    <KeyButton in-row="pin" look="icon" small class="quick-act" tabindex="-1" :label="place ? `Take the pin of ${called} off` : `Pin ${called}`" @press="emit('turn')">
      <ShapeIcon :shape="place ? 'close' : 'pin'" />
    </KeyButton>
  </div>
</template>
