<script setup lang="ts">
// A document's kind, and the fields that kind has. A value is picked first and set by its key, as
// each step of the arrows in a list would be a run. A field of the level's own template can be not set
// (the document is older than it), or have a word that the template lists no more: both show as they are.
import { computed, reactive, ref, watch } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import type { Document, Kind } from './shapes'

const props = defineProps<{ document: Document; kinds: Kind[]; fixed: string | null; making: string | null; /** A field that shows elsewhere. */ without?: string }>()
const emit = defineEmits<{ kind: [string]; fields: [Record<string, string>] }>()
const kind = ref('')
watch(() => props.document.kind, (now) => { kind.value = now }, { immediate: true })
const names = computed(() => [...new Set([...props.kinds.map(({ name }) => name), props.document.kind])])
const about = computed(() => props.kinds.find(({ name }) => name === kind.value)?.about)
const fields = computed(() => props.kinds.find(({ name }) => name === props.document.kind)?.fields ?? [])
const shown = computed(() => fields.value.filter(({ name }) => name !== props.without))
const has = computed<Record<string, string>>(() => ({ ...props.document.fields, ...props.document.own_fields }))
const picked = reactive<Record<string, string>>({})
watch(() => JSON.stringify([has.value, fields.value.map(({ name }) => name)]), () => {
  Object.assign(picked, Object.fromEntries(fields.value.map(({ name }) => [name, has.value[name] ?? ''])))
}, { immediate: true })
const choicesOf = (field: Kind['fields'][number]) => { const its = has.value[field.name] ?? ''; return field.choices.includes(its) ? field.choices : [its, ...field.choices] }
const others = computed(() => Object.fromEntries(fields.value
  .filter(({ name }) => picked[name] && picked[name] !== has.value[name])
  .map(({ name }) => [name, picked[name] ?? ''])))
const labelOf = (name: string) => name.charAt(0).toUpperCase() + name.slice(1)
</script>

<template>
  <label class="labelled">
    <span class="muted">Kind</span>
    <select v-model="kind" aria-label="Kind" :disabled="!!fixed" :title="about">
      <option v-for="name in names" :key="name">{{ name }}</option>
    </select>
  </label>
  <KeyButton v-if="kind !== document.kind" act="setPicked" small look="main" :unavailable="making" @press="emit('kind', kind)">Make it: {{ kind }}</KeyButton>
  <label v-for="field in shown" :key="field.name" class="labelled">
    <span class="muted">{{ labelOf(field.name) }}</span>
    <select v-model="picked[field.name]" :aria-label="labelOf(field.name)" :disabled="!!fixed" :title="field.help">
      <option v-for="choice in choicesOf(field)" :key="choice" :value="choice">{{ visible(choice) || 'not set' }}</option>
    </select>
  </label>
  <KeyButton v-if="Object.keys(others).length" v-bind="kind === document.kind ? { act: 'setPicked' as const } : { alike: true as const }" small look="main" :unavailable="making" @press="emit('fields', others)">
    Set {{ Object.entries(others).map(([name, value]) => `${name} to ${visible(value)}`).join(', ') }}
  </KeyButton>
  <span v-if="kinds.length && !fields.length" class="muted">No extra fields for this kind</span>
</template>
