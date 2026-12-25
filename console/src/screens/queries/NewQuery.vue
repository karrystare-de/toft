<script setup lang="ts">
// A new query: its name, its engine and its first text. What was typed stays until it is saved,
// also when the form is closed.
import { computed, ref, shallowRef, watch } from 'vue'
import { failureOf, inLevel, type Issue, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { tell } from '../../notices'
import { newTexts, type NewText } from './drafts'
import { ENGINES } from './shapes'

const props = defineProps<{ level: string }>()
const emit = defineEmits<{ cancel: []; done: [name: string] }>()
const text = ref<NewText>(newTexts.get(props.level) ?? { name: '', engine: ENGINES[0], description: '', sql: '' })
watch(text, (now) => newTexts.set(props.level, { ...now }), { deep: true, flush: 'sync' })
const failure = shallowRef<Issue | null>(null)
const { alone, making } = useOneAtATime()
const why = computed(() => making.value ?? (!text.value.name.trim() ? 'It needs a name' : !text.value.sql.trim() ? 'It needs its SQL' : null))

const save = () => alone(async () => {
  const { engine, description, sql } = text.value
  const name = text.value.name.trim()
  failure.value = null
  try {
    const { rev, warnings } = await post<{ rev: number; warnings?: Issue[] }>(
      inLevel(props.level, 'query', name, 'save'), { sql, engine, after: 0, ...(description.trim() ? { description: description.trim() } : {}) },
    )
    // what was typed while the save was under way is another text: it stays
    if (text.value.sql === sql) newTexts.delete(props.level)
    tell(`Saved ${name} as rev ${rev}`, { warnings })
    emit('done', name)
  } catch (error) {
    failure.value = failureOf(error)
  }
})
</script>

<template>
  <FormBox title="New query" @cancel="emit('cancel')">
    <p class="muted">The first save keeps it as rev 1. It must be one SELECT, or WITH … SELECT.</p>
    <label class="stack">Name<input v-model="text.name" class="line mono" type="text" maxlength="100" autocomplete="one-time-code" form="nowhere" spellcheck="false" placeholder="for example returns_by_reason"></label>
    <label class="stack">Engine<select v-model="text.engine" aria-label="Engine"><option v-for="engine in ENGINES" :key="engine">{{ engine }}</option></select></label>
    <label class="stack">What it answers, in a few words<input v-model="text.description" class="line" type="text" maxlength="2000" autocomplete="one-time-code" form="nowhere"></label>
    <div class="stack">
      <span>Its SQL</span>
      <SqlEditor v-model="text.sql" label="The query's SQL" :engine="text.engine" />
      <span class="muted small">Name what changes from run to run as a bind: {{ text.engine === 'postgres' ? '%(day)s' : ':day' }}.</span>
    </div>
    <ErrorBox v-if="failure" :issue="failure" />
    <p class="small"><TypedCommand :command="`--tenant ${level} query save ${/^[a-z0-9._-]+$/.test(text.name.trim()) ? text.name.trim() : 'NAME'} --file FILE --engine ${text.engine}`" /></p>
    <div class="row end">
      <KeyButton keys="Escape" @press="emit('cancel')">Close, and keep what I typed</KeyButton>
      <KeyButton keys="Ctrl+S" look="main" :unavailable="why" @press="save">Save</KeyButton>
    </div>
  </FormBox>
</template>
