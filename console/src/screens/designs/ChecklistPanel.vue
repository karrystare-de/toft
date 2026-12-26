<script setup lang="ts">
// A design's review checklist: its template's lines and its own, each ticked when it holds.
import { computed, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { focusedNow } from '../../keys'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import { useUnsent } from '../../unsent'
import type { DesignActs } from './design'
import { aOf, byTopic, type ChecklistLine } from './shapes'

const OWN = 'This design' // what a line without a topic stands under
const props = defineProps<{ acts: DesignActs; fixed: string | null }>()
const design = computed(() => props.acts.design.value)
const topics = computed(() => byTopic(design.value?.checklist ?? []))
const done = (lines: ChecklistLine[]) => lines.filter((one) => props.acts.isTicked(one)).length

const text = useUnsent('a line of the checklist')
const topic = ref('')
const field = useTemplateRef('field')
const heads = useTemplateRef('heads')
/** Several can be typed one after the other: the field is free at once, and one that was refused
 * comes back to it. */
async function add(): Promise<void> {
  field.value?.focus()
  const said = text.value.trim()
  if (!said) return
  text.value = ''
  if (!await props.acts.add(said, topic.value || null)) text.value = [said, text.value].filter(Boolean).join(' ')
}
async function remove(one: ChecklistLine): Promise<void> {
  if (await props.acts.remove(one)) (field.value ?? heads.value)?.focus()
}
</script>

<template>
  <p v-if="!design" class="muted">Asking for the checklist…</p>
  <template v-else>
    <p ref="heads" class="muted small" tabindex="-1">The review checklist of {{ aOf(visible(design.template)) }} design. Tick a line when it holds; a line you add is for this design only.</p>
    <section v-for="[name, lines] in topics" :key="name" class="topic" :aria-label="visible(name)">
      <div class="row"><b class="grow">{{ visible(name) }}</b><span class="muted small">{{ done(lines) }} of {{ lines.length }}</span></div>
      <div v-for="one in lines" :key="one.line" class="row checklist-line">
        <label class="grow" :title="fixed ?? undefined">
          <input type="checkbox" :checked="acts.isTicked(one)" :disabled="!!fixed" @change="acts.tick(one)">
          <span>{{ visible(one.text) }} <span v-if="one.ticked_at && acts.isTicked(one)" class="muted small" :title="wholeMoment(one.ticked_at)">ticked {{ ago(one.ticked_at) }}</span></span>
        </label>
        <KeyButton v-if="one.own && !fixed" alike small look="bare" @press="remove(one)">Remove{{ ' ' }}<span class="hidden">{{ visible(one.text) }}</span></KeyButton>
      </div>
    </section>
    <div v-if="!fixed" class="stack add-line">
      <input ref="field" v-model="text" type="text" class="line" aria-label="Add a line for this design" placeholder="Add a line for this design" maxlength="200" autocomplete="one-time-code" form="nowhere" @keydown.enter.prevent="add">
      <div class="row">
        <label class="labelled grow"><span class="muted small">Under</span>
          <select v-model="topic" aria-label="Under">
            <option value="">{{ OWN }}</option>
            <option v-for="[name] in topics.filter(([each]) => each !== OWN)" :key="name" :value="name">{{ visible(name) }}</option>
          </select>
        </label>
        <KeyButton act="confirm" :key-when="() => field === focusedNow()" small @press="add">Add</KeyButton>
      </div>
    </div>
  </template>
</template>
