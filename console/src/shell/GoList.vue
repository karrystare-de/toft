<script setup lang="ts">
// The screens and the letters that open each after G, as the menu groups them.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyHint from '../components/KeyHint.vue'
import { isBuilt, screenIn } from '../goto'
import { GLOBAL } from '../screens'
import { type Lettered, startingWith } from './going'

/** `first`: the letter that was typed already. */
const props = defineProps<{ level: string | null; first?: string }>()
const emit = defineEmits<{ go: [] }>()
const groups = computed(() => startingWith(props.first ?? ''))
/** Its name around the letter that opens it; one that has it nowhere says why. */
function named({ label, go, also }: Lettered): { before: string; letter: string; after: string; why?: string } {
  const letter = go.slice(-1).toLowerCase()
  const at = [label.toLowerCase().search(new RegExp(`\\b${letter}`)), label.toLowerCase().indexOf(letter)].find((place) => place >= 0)
  if (at === undefined) return { before: label, letter: '', after: '', why: also && `(${also[0]})` }
  return { before: label.slice(0, at), letter: label.slice(at, at + 1), after: label.slice(at + 1) }
}
const shown = computed(() => groups.value.map(({ name, screens }) => ({ name, lines: screens.map((screen) => ({ screen, isLater: !isBuilt(screen) && screen !== GLOBAL, ...named(screen) })) })))
</script>

<template>
  <div class="go-list">
    <div v-for="group in shown" :key="group.name" class="go-group">
      <h3>{{ group.name }}</h3>
      <RouterLink v-for="{ screen, isLater, before, letter, after, why } in group.lines" :key="screen.path" class="go-line" :class="{ later: isLater }" :to="screenIn(level, screen)" @click="emit('go')">
        <span class="combos"><template v-for="one in screen.go.split(' ')" :key="one"><KeyHint :keys="one" said />{{ ' ' }}</template></span>
        <span>{{ before }}<b v-if="letter">{{ letter }}</b>{{ after }}<span v-if="why || isLater" class="muted">{{ why ? ` ${why}` : '' }}{{ isLater ? ' not built yet' : '' }}</span></span>
      </RouterLink>
    </div>
  </div>
</template>
