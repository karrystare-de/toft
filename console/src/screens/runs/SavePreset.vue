<script setup lang="ts">
// Keep a call under a name: a run's (`from: { run_id }`), its operation and what history kept of
// its params, or that of one of personal's presets (`{ of }`) as one of the tenant's own.
import { computed, ref, shallowRef, useId } from 'vue'
import { type Failure, failureOf, inLevel, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ValueTable from '../../components/ValueTable.vue'
import { visible } from '../../text'
import { DRY_RUN } from '../search/form'
import type { Saved, ToGive } from './shapes'

const props = defineProps<{
  level: string
  title: string
  /** The name to begin with. */
  called: string
  operation: string
  params: Record<string, unknown>
  asks: ToGive[]
  from: { run_id: string } | { of: string }
}>()
const emit = defineEmits<{ saved: [Saved]; cancel: [] }>()
const name = ref(props.called)
const id = useId()
const given = computed(() => Object.fromEntries(Object.entries(props.params).filter(([, value]) => value !== null)))
const saving = ref(false)
const refused = shallowRef<Failure | null>(null)
async function save(): Promise<void> {
  if (saving.value) return
  saving.value = true
  refused.value = null
  try {
    emit('saved', await post<Saved>(inLevel(props.level, 'presets'), { name: name.value.trim(), ...props.from }))
  } catch (error) {
    refused.value = failureOf(error)
  } finally {
    saving.value = false
  }
}
const cannot = computed(() => (saving.value ? 'It is being saved' : name.value.trim() ? null : 'Give it a name first'))
</script>

<template>
  <FormBox :title="title" @cancel="emit('cancel')">
    <p class="muted">
      It keeps the call of <code>{{ visible(operation) }}</code> with the params below. Presets lists it, and runs it with these or with others.
    </p>
    <div class="param">
      <div class="param-name"><label :for="id"><b>Name</b></label></div>
      <div class="param-value">
        <input :id="id" v-model="name" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere" spellcheck="false" :aria-describedby="`${id}-help`" @focus="($event.target as HTMLInputElement).select()">
        <div :id="`${id}-help`" class="muted small">Lower-case letters, digits, _, . and -.</div>
      </div>
    </div>
    <ValueTable v-if="Object.keys(given).length" :values="given" />
    <p v-if="asks.length" class="small">Not saved, and asked for each time it runs: <code>{{ visible(asks.map(({ field }) => field).join(', ')) }}</code>.</p>
    <p v-if="params[DRY_RUN] === true" class="small">It was a dry run, and each run of the preset is one until its form says otherwise.</p>
    <ErrorBox v-if="refused" :issue="refused" />
    <div class="row ends">
      <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton keys="Enter" look="main" :unavailable="cannot" @press="save">Save</KeyButton>
    </div>
  </FormBox>
</template>
