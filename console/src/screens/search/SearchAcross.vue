<script setup lang="ts">
// Search in Global: how many artifacts match in each level, never which.
import { computed, useTemplateRef } from 'vue'
import { countMatches } from '../../across'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { useFilters } from '../../filters'
import { useKey } from '../../keys'
import { pageIn } from '../../levels'
import { lookingFor } from '../../looking'
import AcrossLevels from '../../shell/AcrossLevels.vue'

const { filters, typing } = useFilters(['text'], { search: true })
const text = typing('text')
const textBox = useTemplateRef('textBox')
useKey(() => 'Alt+Q', () => textBox.value?.focus())
const looked = computed(() => filters.value.text.trim())
const count = async (level: string, signal: AbortSignal) =>
  looked.value ? countMatches(level, looked.value, signal) : 'Search there'
const to = (level: string) => lookingFor(pageIn(level, 'search'), looked.value)
</script>

<template>
  <AcrossLevels title="Search and commands" :count="count" :asked="looked" :to="to">
    <label class="field">
      <ShapeIcon shape="search" />
      <input ref="textBox" v-model="text" type="search" aria-label="Search every level" maxlength="500" autocomplete="one-time-code" form="nowhere" placeholder="Count what matches in each level"><KeyHint keys="Alt+Q" />
    </label>
    <p><b>Global shows counts only.</b> Pick a level to see what matches there{{ looked ? '' : ', and to run an operation in it' }}.</p>
  </AcrossLevels>
</template>
