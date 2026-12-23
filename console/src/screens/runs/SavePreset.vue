<script setup lang="ts">
// Keep a run's call under a name: its operation and what history kept of its params.
import { computed, ref, shallowRef, useId } from 'vue'
import { type Failure, failureOf, inLevel, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ValueTable from '../../components/ValueTable.vue'
import { visible } from '../../text'
import { isDropped, nameFor } from './again'
import type { Run, Saved } from './shapes'

const props = defineProps<{ level: string; run: Run }>()
const emit = defineEmits<{ saved: [Saved]; cancel: [] }>()
const name = ref(nameFor(props.run.operation, props.run.about))
const id = useId()
const params = computed(() => Object.fromEntries(Object.entries(props.run.params ?? {}).filter(([, value]) => value !== null)))
const asked = computed(() => Object.entries(params.value).filter(([, value]) => isDropped(value)).map(([field]) => field))
const saving = ref(false)
const refused = shallowRef<Failure | null>(null)
async function save(): Promise<void> {
  if (saving.value) return
  saving.value = true
  refused.value = null
  try {
    emit('saved', await post<Saved>(inLevel(props.level, 'presets'), { name: name.value.trim(), run_id: props.run.run_id }))
  } catch (error) {
    refused.value = failureOf(error)
  } finally {
    saving.value = false
  }
}
const cannot = computed(() => (saving.value ? 'It is being saved' : name.value.trim() ? null : 'Give it a name first'))
</script>

<template>
  <FormBox title="Save as preset" @cancel="emit('cancel')">
    <p class="muted">
      It keeps the call of <code>{{ visible(run.operation) }}</code> with the params below. Presets lists it, and runs it with these or with others.
    </p>
    <div class="param">
      <div class="param-name"><label :for="id"><b>Name</b></label></div>
      <div class="param-value">
        <input :id="id" v-model="name" type="text" maxlength="200" autocomplete="off" spellcheck="false" :aria-describedby="`${id}-help`" @focus="($event.target as HTMLInputElement).select()">
        <div :id="`${id}-help`" class="muted small">Lower-case letters, digits, _, . and -.</div>
      </div>
    </div>
    <ValueTable v-if="Object.keys(params).length" :values="params" />
    <p v-if="asked.length" class="small">Not saved, and asked for each time it runs: <code>{{ visible(asked.join(', ')) }}</code>.</p>
    <ErrorBox v-if="refused" :issue="refused" />
    <div class="row ends">
      <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton keys="Enter" look="main" :unavailable="cannot" @press="save">Save</KeyButton>
    </div>
  </FormBox>
</template>
