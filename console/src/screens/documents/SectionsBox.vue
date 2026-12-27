<script setup lang="ts">
// The sections that the template of a document's kind has and the document has not, as a dry run lists
// them. Those that are ticked are put in; nothing else of the text changes.
import { computed, onMounted, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { type Failure, failureOf } from '../../api'
import { useRefused } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import { openNamed } from '../artifacts/address'
import { many } from '../tasks/tasks'
import type { DocumentActs } from './acts'
import type { MissingSections } from './shapes'

const props = defineProps<{ level: string; title: string; acts: DocumentActs }>()
const emit = defineEmits<{ close: [] }>()
const found = shallowRef<MissingSections | null>(null)
const failure = shallowRef<Failure | null>(null)
const picked = ref<number[]>([]) // by their place: two of a template may have one name
const { refused, refuse } = useRefused()
async function look(): Promise<void> {
  failure.value = null
  try {
    const answer = found.value = await props.acts.missing()
    picked.value = answer.missing.flatMap(({ adds }, at) => (adds ? [at] : []))
  } catch (error) {
    failure.value = failureOf(error)
  }
}
onMounted(look)
const toggle = (at: number) => {
  picked.value = picked.value.includes(at) ? picked.value.filter((one) => one !== at) : [...picked.value, at]
}
const names = computed(() => (found.value?.missing ?? []).filter((_, at) => picked.value.includes(at)).map(({ section }) => section))
const cannot = computed(() => props.acts.making.value ?? (names.value.length ? null : 'Tick a section first'))
async function add(): Promise<void> {
  if (cannot.value) return
  refused.value = null
  const done = await props.acts.addSections(names.value, (why) => {
    refuse(why, 'The sections', `added to “${visible(props.title)}”`)
    void look() // the text may be another one by now
  })
  if (done) emit('close')
}
</script>

<template>
  <FormBox title="Add missing sections" @cancel="emit('close')">
    <ErrorBox v-if="failure" :issue="failure" />
    <p v-else-if="!found" class="muted" role="status">Looking at what its template has…</p>
    <template v-else>
      <p v-if="found.missing.length" class="muted">
        “{{ visible(title) }}” has not these sections of <RouterLink :to="openNamed(level, 'template', found.template)">the {{ visible(found.template) }} template</RouterLink>.
        Each goes where the template has it. The text that is there stays as it is.
      </p>
      <p v-else>Nothing is missing: “{{ visible(title) }}” has every section of <RouterLink :to="openNamed(level, 'template', found.template)">the {{ visible(found.template) }} template</RouterLink>.</p>
      <label v-for="(one, at) in found.missing" :key="at" class="choice ticked">
        <input type="checkbox" :checked="picked.includes(at)" @change="toggle(at)">
        <span class="choice-label">{{ visible(one.section) }} <span class="muted small">{{ visible(one.where) }}<template v-if="one.was_there"> · it was here before: renamed, or taken out</template></span></span>
      </label>
    </template>
    <ErrorBox v-if="refused" :issue="refused" />
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('close')">{{ found?.missing.length ? 'Cancel' : 'Close' }}</KeyButton>
      <KeyButton v-if="found?.missing.length" act="doIt" look="main" :unavailable="cannot" @press="add">{{ names.length ? `Add ${many(names.length, 'section')}` : 'Add them' }}</KeyButton>
    </div>
  </FormBox>
</template>
