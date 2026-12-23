<script setup lang="ts">
// Keep a call under a name: a run's (`from: { run_id }`), its operation and what history kept of
// its params; the one a form holds (`{ operation, params }`); or that of one of personal's presets
// (`{ of }`) as one of the tenant's own. A name that is taken is replaced only when that is asked for.
import { computed, ref, shallowRef, useId } from 'vue'
import { Failure, failureOf, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import ValueTable from '../../components/ValueTable.vue'
import { visible } from '../../text'
import { DRY_RUN, postForm, type Problem } from '../search/form'
import type { Saved, ToGive } from './shapes'

const props = defineProps<{
  level: string
  title: string
  /** The name to begin with. */
  called: string
  operation: string
  params: Record<string, unknown>
  asks: Pick<ToGive, 'field'>[]
  from: { run_id: string } | { of: string } | { operation: string; params: Record<string, unknown> }
  /** The description to begin with. */
  described?: string | null
}>()
const emit = defineEmits<{ saved: [Saved]; cancel: [] }>()
const name = ref(props.called)
const description = ref(props.described ?? '')
const id = useId()
const given = computed(() => Object.fromEntries(Object.entries(props.params).filter(([, value]) => value !== null)))
const saving = ref(false)
const refused = shallowRef<Failure | null>(null)
/** The name that is taken, while it is still the one that is typed: its preset may be replaced. */
const taken = ref<string | null>(null)
const mayReplace = computed(() => taken.value !== null && taken.value === name.value.trim())
async function save(replace = false): Promise<void> {
  if (cannot.value) return
  saving.value = true
  refused.value = null
  const called = name.value.trim()
  try {
    const said = await postForm<Saved | { problems: Problem[] }>(props.operation, inLevel(props.level, 'presets'), {
      name: called, ...props.from, description: description.value.trim() || undefined, replace: replace || undefined,
    })
    if (!('problems' in said)) return emit('saved', { ...said, replaced: replace })
    const [first] = said.problems
    refused.value = new Failure({ code: 'INVALID_PARAMS', message: `${first?.field}: ${first?.message}`, hint: 'Close this, and put it right in the form.' })
  } catch (error) {
    taken.value = failureOf(error).code === 'PRESET_EXISTS' ? called : null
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
    <div class="param">
      <div class="param-name"><label :for="`${id}-for`"><b>Description</b></label><span class="muted small">optional</span></div>
      <div class="param-value">
        <input :id="`${id}-for`" v-model="description" type="text" maxlength="2000" autocomplete="one-time-code" form="nowhere" :aria-describedby="`${id}-for-help`">
        <div :id="`${id}-for-help`" class="muted small">What it is for, in a sentence.</div>
      </div>
    </div>
    <ValueTable v-if="Object.keys(given).length" :values="given" />
    <p v-if="asks.length" class="small">Not saved, and asked for each time it runs: <code>{{ visible(asks.map(({ field }) => field).join(', ')) }}</code>.</p>
    <p v-if="params[DRY_RUN] === true" class="small">It was a dry run, and each run of the preset is one until its form says otherwise.</p>
    <ErrorBox v-if="refused" :issue="refused" />
    <p v-if="mayReplace" class="row">
      <KeyButton keys="Alt+R" look="danger" :unavailable="cannot" @press="save(true)">Replace it</KeyButton>
      <span class="small">What it calls now is replaced, and toft keeps no copy of that.</span>
    </p>
    <div class="row ends">
      <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton keys="Enter" look="main" :unavailable="cannot" @press="save()">Save</KeyButton>
    </div>
  </FormBox>
</template>
