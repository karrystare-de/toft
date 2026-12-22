<script setup lang="ts">
// Search in Global: how many artifacts match in each level, never which.
import { computed, useTemplateRef } from 'vue'
import { get, inLevel } from '../../api'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { useFilters } from '../../filters'
import { useKey } from '../../keys'
import { pageIn, withQuery } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'

const { filters, typing } = useFilters(['text'])
const text = typing('text')
const textBox = useTemplateRef('textBox')
useKey(() => 'Alt+Q', () => textBox.value?.focus())
const looked = computed(() => filters.value.text.trim())
async function count(level: string, signal: AbortSignal): Promise<string> {
  if (!looked.value) return 'Search there'
  const own = level === 'personal' ? {} : { level: 'tenant' }
  const { artifacts, more } = await get<{ artifacts: number; more: boolean }>(
    inLevel(level, 'search', 'matches'), { text: looked.value, part: true, ...own }, signal,
  )
  return `${artifacts}${more ? ' or more' : ''} match${artifacts === 1 ? '' : 'es'}`
}
const to = (level: string) => withQuery(pageIn(level, 'search'), looked.value ? { text: looked.value } : {})
</script>

<template>
  <AcrossLevels title="Search and commands" :count="count" :asked="looked" :to="to">
    <label class="field">
      <ShapeIcon shape="search" />
      <input ref="textBox" v-model="text" type="search" aria-label="Search every level" maxlength="500" autocomplete="off" placeholder="Count what matches in each level"><KeyHint keys="Alt+Q" />
    </label>
    <p><b>Global shows counts only.</b> Pick a level to see what matches there{{ looked ? '' : ', and to run an operation in it' }}.</p>
  </AcrossLevels>
</template>
