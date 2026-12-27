<script setup lang="ts">
// The sections a design has by its template, each with whether something is written in it, and what
// it is for while nothing is. One goes to its place in the text.
import { computed, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import type { Keeper } from '../documents/keeper'
import type { DesignActs } from './design'
import { ofDesigns, type Template, type Templates } from './shapes'
import { type State, statesOf } from './sections'

const props = defineProps<{ level: string; acts: DesignActs; keeper: Keeper }>()
const emit = defineEmits<{ go: [heading: string] }>()
const templates = shallowRef<Template[]>([])
usePoll<Templates>({
  ask: (signal) => get(inLevel(props.level, 'designs', 'templates'), {}, signal),
  got: (answer) => { templates.value = ofDesigns(answer) },
  every: () => null,
})
const template = computed(() => templates.value.find(({ name }) => name === props.acts.design.value?.template))
const sections = computed(() => {
  void props.keeper.state.keptAt // it is looked at again when it is kept
  void props.acts.design.value
  if (!template.value) return []
  const states = statesOf(props.keeper.text(), template.value.sections, template.value.text)
  return template.value.sections.map((one, at) => ({ ...one, state: states[at] ?? 'gone' }))
})
const SAID: Record<State, string> = { written: 'written', empty: 'empty', gone: 'not in the text' }
</script>

<template>
  <nav v-if="sections.length" class="design-sections" aria-label="Sections">
    <b class="muted small">Sections</b>
    <div v-for="{ title, about, state } in sections" :key="title" class="design-section" :class="`is-${state}`">
      <KeyButton alike look="bare" :unavailable="state === 'gone' ? 'The text has no section of that name any more' : null" @press="emit('go', title)">
        <span class="design-sign"><ShapeIcon v-if="state === 'written'" shape="tick" /></span>{{ visible(title) }}{{ ' ' }}<span :class="state === 'written' ? 'hidden' : 'muted small'">{{ SAID[state] }}</span>
      </KeyButton>
      <span v-if="state === 'empty'" class="muted small">{{ visible(about) }}</span>
    </div>
  </nav>
</template>
