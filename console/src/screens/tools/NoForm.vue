<script setup lang="ts">
// What stands in the place of the form an operation has not: why, and how it starts instead.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { failureOf } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { copyText } from '../../copy'
import { pageIn, start } from '../../levels'
import { tell, tellFailure } from '../../notices'
import { visible } from '../../text'
import { groupOf, screenFor } from './groups'
import { isAlone, isKit, shortOf, type Tool } from './tools'

const props = defineProps<{ level: string; tool: Tool; tools: Tool[] }>()
const where = computed(() => props.tool.no_form?.where ?? '')
const TITLES: Record<string, string> = {
  alone: 'This kit has no form yet', python: 'This one starts in Python', terminal: 'This one starts in a terminal', runs: 'This one starts from a run or a preset',
}
/** The words that start it, as they are typed. */
const typed = computed(() => {
  const how = props.tool.no_form?.how ?? null
  return where.value === 'terminal' && how ? `${start.value?.toft ?? 'toft'} --tenant ${props.level} ${how}` : how
})
const inFolder = computed(() => where.value === 'terminal' && (start.value?.toft ?? 'toft') !== 'toft')
/** The screen that shows a saved query's rows. */
const queries = computed(() => (where.value === 'python' && groupOf(props.tool) === 'query' ? screenFor('query') : null))
const LIKE = 4
/** Kits on the same subject that have a form. */
const like = computed(() => {
  const mine = new Set(props.tool.kit?.tags.filter((tag) => tag !== 'utility'))
  return props.tools.filter((one) => isKit(one) && !isAlone(one) && one.kit?.tags.some((tag) => mine.has(tag))).slice(0, LIKE)
})
async function copy(): Promise<void> {
  if (!typed.value) return
  try {
    await copyText(typed.value, 'it')
    tell(`Copied: ${typed.value}`)
  } catch (error) {
    tellFailure(failureOf(error))
  }
}
</script>

<template>
  <section class="card" :aria-label="TITLES[where]">
    <h2>{{ TITLES[where] }}</h2>
    <p v-if="where === 'alone'"><span class="code">KIT_NOT_READY</span> toft has no interface for {{ visible(shortOf(tool)) }} yet.</p>
    <p v-else>toft’s console does not run it: {{ visible(tool.no_form?.why ?? '') }}.</p>
    <div v-if="typed" class="fix row">
      <span class="grow"><b>{{ where === 'alone' ? 'Run it standalone' : where === 'python' ? 'In a notebook or a script' : 'In a terminal' }}:</b> <code>{{ visible(typed) }}</code><template v-if="inFolder"> in the folder you started the console in</template></span>
      <KeyButton act="copyCall" small @press="copy">Copy it</KeyButton>
    </div>
    <p v-if="queries">In the console, <RouterLink :to="pageIn(level, ...queries.path)">{{ queries.label }}</RouterLink> shows the rows of a saved query.</p>
    <p v-if="where === 'runs'">Open <RouterLink :to="pageIn(level, 'runs')">a run</RouterLink> and press Re-run, or open <RouterLink :to="pageIn(level, 'presets')">a preset</RouterLink>: its form is there.</p>
    <template v-if="where === 'alone'">
      <p class="muted">Run that way it reads its settings from its own .env, and toft records nothing.<template v-if="like.length"> These kits on the same subject have a form:</template></p>
      <div v-if="like.length" class="row">
        <RouterLink v-for="one in like" :key="one.name" class="button chip" :to="pageIn(level, 'commands', one.name)"><span class="mono">{{ visible(one.name) }}</span></RouterLink>
      </div>
    </template>
  </section>
</template>
