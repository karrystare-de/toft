<script setup lang="ts">
// One copy: its name in Personal, what stays behind, what was found in it, and its text.
import { computed, useId, useTemplateRef } from 'vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimedWords from '../../components/TimedWords.vue'
import { many as counted, visible } from '../../text'
import { timed } from '../../time'
import CopyText from './CopyText.vue'
import FindingsTable from './FindingsTable.vue'
import type { Finding, Thing } from './shapes'
import type { Promote } from './store'
import { isTitle, typeOf } from './words'
import { mineOf, nameOf } from './work'

const props = defineProps<{ promote: Promote; thing: Thing }>()
const { level, work, running } = props.promote
const field = useId()
const id = computed(() => props.thing.id)
const copy = computed(() => work.value.scan?.copies[id.value])
const out = computed(() => mineOf(work.value, id.value).out)
const name = computed({
  get: () => nameOf(work.value, id.value),
  set: (now) => props.promote.rename(id.value, now),
})
const nameProblem = computed(() => {
  if (!name.value.trim()) return 'It needs a name.'
  return name.value === copy.value?.name ? copy.value.name_problem : null
})
/** A project's part that lists its files has one on each line. */
const files = computed(() => {
  const { originals } = work.value
  const listed = originals[id.value]?.['./file names'] ?? originals[id.value]?.['file names']
  return listed ? listed.split('\n').filter(Boolean).length : 0
})
const typeLine = computed(() => [
  typeOf(props.thing), ...(props.thing.type === 'project' && files.value ? [counted(files.value, 'tracked file')] : []),
  `last changed ${timed(props.thing.updated_at)}`,
].join(' · '))

const text = useTemplateRef('text')
const showLine = (finding: Finding) => text.value?.show(finding)
const heading = useTemplateRef('heading')
defineExpose({ heading })
</script>

<template>
  <div class="copy">
    <div class="row">
      <div class="grow">
        <h2 ref="heading" class="copy-name" tabindex="-1" :class="{ mono: !isTitle(thing.type) }">{{ visible(thing.name) }}</h2>
        <div class="muted small"><TimedWords :text="visible(typeLine)" /></div>
      </div>
      <!-- one button for both, so the focus stays on it -->
      <KeyButton act="leaveOut" :unavailable="running === 'copy' ? 'They are being copied' : null" @press="promote.toggle(thing.id)">{{ out ? 'Take it along after all' : 'Leave it out' }}</KeyButton>
    </div>
    <div v-if="out" class="empty">Left out: it stays in {{ visible(level) }}, and what is in it no longer holds the others up.</div>
    <template v-else>
      <div class="card" :class="{ wrong: nameProblem }">
        <label class="row" :for="field"><span class="muted small">Its name in Personal</span>
          <input
            :id="field" v-model="name" type="text" class="name-field" :class="{ mono: !isTitle(thing.type) }" autocomplete="one-time-code" form="nowhere" spellcheck="false"
            :aria-invalid="!!nameProblem" :aria-describedby="nameProblem ? `${field}-wrong` : undefined"
          >
        </label>
        <p v-if="nameProblem" :id="`${field}-wrong`" class="problem" role="alert">{{ visible(nameProblem) }}</p>
        <p v-for="(note, at) in copy?.notes" :key="at" class="small">{{ visible(note) }}</p>
      </div>
      <ErrorBox v-if="copy?.problem" class="card" :issue="{ code: 'NOT_COPIED', message: copy.problem, hint: copy.parts.length ? 'Change the copy, or leave it out.' : 'Leave it out, or put the original right and scan again.' }" />
      <template v-if="copy">
        <FindingsTable v-if="copy.findings.length" :key="thing.id" :promote="promote" :copy="copy" @line="showLine" />
        <CopyText v-if="copy.parts.length" :key="thing.id" ref="text" :promote="promote" :copy="copy" />
      </template>
      <div v-else class="empty">It was not looked through yet. Scan again to see what is in it.</div>
    </template>
  </div>
</template>
