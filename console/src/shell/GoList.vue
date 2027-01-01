<script setup lang="ts">
// What opens after G: the first nine pins by their number, and the screens by their letters, as the menu groups
// them.
import { computed } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import KeyHint from '../components/KeyHint.vue'
import { isBuilt, screenIn } from '../goto'
import type { Pin } from '../pages'
import { usePinning } from '../pinning'
import { BY_DIGIT, calledIn, keyOf, useQuicks, wayTo } from '../quicks'
import { type Lettered, startingWith } from './going'

/** `first`: the letter that was typed already. */
const props = defineProps<{ level: string | null; first?: string }>()
const emit = defineEmits<{ go: [] }>()
const groups = computed(() => startingWith(props.first ?? '', props.level))
const quicks = useQuicks(() => props.level)
const pins = computed(() => (props.first ? [] : quicks.value?.pins.slice(0, BY_DIGIT) ?? []))
const router = useRouter()
const { openGone } = usePinning(() => props.level)
function open(one: Pin, event: MouseEvent, navigate: (event: MouseEvent) => unknown): void {
  if (!one.gone) void navigate(event)
  else {
    event.preventDefault()
    openGone(one, router)
  }
  emit('go')
}
/** Its name around the letter that opens it; one that has it nowhere says why. */
function named({ label, go, also }: Lettered): { before: string; letter: string; after: string; why?: string } {
  const letter = go.slice(-1)
  const at = [`\\b${letter}`, letter].map((one) => label.search(new RegExp(one, 'i'))).find((place) => place >= 0)
  if (at === undefined) return { before: label, letter: '', after: '', why: also && `(${also[0]})` }
  return { before: label.slice(0, at), letter: label.slice(at, at + 1), after: label.slice(at + 1) }
}
const shown = computed(() => groups.value.map(({ name, screens }) => ({ name, lines: screens.map((screen) => ({ screen, isLater: !isBuilt(screen), ...named(screen) })) })))
</script>

<template>
  <div class="go-list">
    <div v-if="level !== null && pins.length" class="go-group">
      <h3>Pinned</h3>
      <RouterLink v-for="(one, place) in pins" :key="keyOf(one)" v-slot="{ href, navigate }" :to="wayTo(level, one)" custom>
        <a class="go-line" :class="{ 'is-gone': one.gone }" :href="href" @click="open(one, $event, navigate)">
          <span class="combos"><KeyHint :keys="`${place + 1}`" said />{{ ' ' }}</span><span class="go-name">{{ calledIn(one) }}<span v-if="one.gone" class="muted"> · gone</span></span>
        </a>
      </RouterLink>
    </div>
    <div v-for="group in shown" :key="group.name" class="go-group">
      <h3>{{ group.name }}</h3>
      <RouterLink v-for="{ screen, isLater, before, letter, after, why } in group.lines" :key="screen.path" class="go-line" :class="{ later: isLater }" :to="screenIn(level, screen)" @click="emit('go')">
        <span class="combos"><template v-for="one in screen.go.split(' ')" :key="one"><KeyHint :keys="one" said />{{ ' ' }}</template></span>
        <span>{{ before }}<b v-if="letter">{{ letter }}</b>{{ after }}<span v-if="why || isLater" class="muted">{{ why ? ` ${why}` : '' }}{{ isLater ? ' · not built yet' : '' }}</span></span>
      </RouterLink>
    </div>
  </div>
</template>
