<script setup lang="ts">
// Keep a call under a name: a run's (`from: { run_id }`), its operation and what history kept of
// its params; or the one a form holds (`{ operation, params }`). A name that is taken is replaced
// only when that is asked for.
import { computed, ref, useId } from 'vue'
import { Failure, failureOf, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import ValueTable from '../../components/ValueTable.vue'
import { useForm } from '../../forms'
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
  from: { run_id: string } | { operation: string; params: Record<string, unknown> }
  /** Says so, wherever its reader is by then. */
  saved: (preset: Saved) => unknown
}>()
const emit = defineEmits<{ cancel: [] }>()
const form = useForm({
  level: props.level, form: 'runs.preset_save', of: JSON.stringify(props.from), name: `a preset of ${visible(props.operation)}`,
  begins: () => ({ name: props.called, description: '' }), close: () => { emit('cancel') },
})
const { now } = form
const id = useId()
const given = computed(() => Object.fromEntries(Object.entries(props.params).filter(([, value]) => value !== null)))
/** The name that is taken, while it is still the one that is typed: its preset may be replaced. */
const taken = ref<string | null>(null)
const mayReplace = computed(() => taken.value !== null && taken.value === now.name.trim())
function save(replace = false): void {
  if (cannot.value) return
  const [{ level, operation, from, saved }, called, description] = [props, now.name.trim(), now.description.trim() || undefined]
  void form.send(async () => {
    try {
      const said = await postForm<Saved | { problems: Problem[] }>(operation, inLevel(level, 'presets'), { name: called, ...from, description, replace: replace || undefined })
      if (!('problems' in said)) {
        saved(Object.assign(said, { replaced: replace })) // the answer itself: a copy has lost its level (`takenBack`)
        return true
      }
      const [first] = said.problems
      return new Failure({ code: 'INVALID_PARAMS', message: `${first?.field}: ${first?.message}`, hint: 'Close this, and put it right in the form.', level })
    } catch (error) {
      taken.value = failureOf(error).code === 'PRESET_EXISTS' ? called : null
      return failureOf(error)
    }
  }, { what: visible(called), done: 'saved' })
}
const cannot = computed(() => (form.going ? 'It is being saved' : now.name.trim() ? null : 'Give it a name first'))
</script>

<template>
  <FormBox :title="title" @cancel="emit('cancel')">
    <KeptHere :form="form" />
    <p class="muted">
      It keeps the call of <code>{{ visible(operation) }}</code> with the params below. Presets lists it, and runs it with these or with others.
    </p>
    <div class="param">
      <div class="param-name"><label :for="id"><b>Name</b></label></div>
      <div class="param-value">
        <input :id="id" v-model="now.name" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere" spellcheck="false" :aria-describedby="`${id}-help`" @focus="($event.target as HTMLInputElement).select()">
        <div :id="`${id}-help`" class="muted small">Lower-case letters, digits, _, . and -.</div>
      </div>
    </div>
    <div class="param">
      <div class="param-name"><label :for="`${id}-for`"><b>Description</b></label><span class="muted small">optional</span></div>
      <div class="param-value">
        <input :id="`${id}-for`" v-model="now.description" type="text" maxlength="2000" autocomplete="one-time-code" form="nowhere" :aria-describedby="`${id}-for-help`">
        <div :id="`${id}-for-help`" class="muted small">What it is for, in a sentence.</div>
      </div>
    </div>
    <ValueTable v-if="Object.keys(given).length" :values="given" />
    <p v-if="asks.length" class="small">Not saved, and asked for each time it runs: <code>{{ visible(asks.map(({ field }) => field).join(', ')) }}</code>.</p>
    <p v-if="params[DRY_RUN] === true" class="small">It was a dry run, and each run of the preset is one until its form says otherwise.</p>
    <ErrorBox v-if="form.refused" :issue="form.refused" />
    <p v-if="mayReplace" class="row">
      <KeyButton act="yes" look="danger" :unavailable="cannot" @press="save(true)">Replace it</KeyButton>
      <span class="small">What it calls now is replaced, and toft keeps no copy of that.</span>
    </p>
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="cannot" @press="save()">Save</KeyButton>
    </div>
  </FormBox>
</template>
