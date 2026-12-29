<script setup lang="ts">
// A field that each new document of the kind has: its name, the words it can say, and the one that a
// new document starts with.
import { computed, useId } from 'vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useForm } from '../../forms'
import { visible } from '../../text'
import type { Own } from './working'

const props = defineProps<{
  level: string; kind: string
  /** The one that is changed; none: a new one. */
  was?: Own
  /** The names that are taken. */
  taken: readonly string[]
}>()
const emit = defineEmits<{ cancel: []; kept: [Own] }>()
const [nameId, choicesId, startsId, helpId] = [useId(), useId(), useId(), useId()]
const form = useForm({
  level: props.level, form: 'a field', of: `${props.kind} ${props.was?.name ?? ''}`, name: props.was ? `the field ${visible(props.was.name)}` : `a field of ${visible(props.kind)}`,
  begins: () => ({
    name: props.was?.name ?? '', said: props.was?.choices.join(props.was.choices.some((one) => one.includes(',')) ? ' | ' : ', ') ?? '', starts: props.was?.default ?? '', help: props.was?.help ?? '',
  }),
  close: () => { emit('cancel') },
})
const { now } = form
/** A | between them lets a word have a comma. */
const choices = computed(() => now.said.split(now.said.includes('|') ? '|' : ',').map((one) => one.trim()).filter(Boolean))
const first = computed(() => (choices.value.includes(now.starts) ? now.starts : choices.value[0] ?? ''))
const wordOf = (text: string) => text.toLowerCase().replace(/[-_\s]+/g, ' ').trim()
/** What the server would refuse as it is saved (`toft_docs.own_fields`), said where it is typed. */
const wrong = computed(() => {
  const called = now.name.trim()
  if (!called) return 'Give it a name first'
  if (!/^[a-z][a-z0-9_]{0,39}$/.test(called)) return 'Its name has small letters, digits and _ only, and a letter first'
  if (called !== props.was?.name && props.taken.includes(called)) return `This kind has a field ${called} already`
  if (choices.value.length < 2) return 'Give it two words or more to pick from'
  if (choices.value.length > 30) return 'It takes 30 words at most'
  if (choices.value.some((one) => one.length > 60)) return 'One of its words is over 60 characters'
  if (new Set(choices.value.map(wordOf)).size < choices.value.length) return 'One of its words is there twice'
  return null
})
/** It is in the working template from then on, which keeps it. */
function keep(): void {
  const field = { name: now.name.trim(), choices: choices.value, default: first.value, help: now.help.trim().replace(/\s+/g, ' ') }
  form.forget()
  emit('kept', field)
}
</script>

<template>
  <FormBox :title="was ? `The field ${visible(was.name)}` : 'A field of its own'" @cancel="emit('cancel')">
    <KeptHere :form="form" :names="{ said: 'list of words', starts: 'word it starts as', help: 'help' }" />
    <p class="muted">Every new document of this kind has it. The ones there are show it as not set.</p>
    <div class="param">
      <div class="param-name"><label :for="nameId"><b>Its name</b></label></div>
      <div class="param-value">
        <input v-if="!was" :id="nameId" v-model="now.name" type="text" maxlength="40" spellcheck="false" autocomplete="one-time-code" form="nowhere" :aria-describedby="`${nameId}-help`">
        <span v-else class="mono">{{ visible(was.name) }}</span>
        <div :id="`${nameId}-help`" class="muted small">{{ was ? 'It stays: documents have it under this name.' : 'Such as decided_by: small letters, digits and _.' }}</div>
      </div>
    </div>
    <div class="param">
      <div class="param-name"><label :for="choicesId"><b>One of</b></label></div>
      <div class="param-value">
        <input :id="choicesId" v-model="now.said" type="text" maxlength="2000" data-between=", " autocomplete="one-time-code" form="nowhere" :aria-describedby="`${choicesId}-help`">
        <div :id="`${choicesId}-help`" class="muted small">The words it can say, with a comma between: kept, dropped, not yet.</div>
      </div>
    </div>
    <div class="param">
      <div class="param-name"><label :for="startsId"><b>Starts as</b></label></div>
      <div class="param-value"><select :id="startsId" :value="first" :disabled="!choices.length" @change="now.starts = ($event.target as HTMLSelectElement).value"><option v-for="one in choices" :key="one">{{ one }}</option></select></div>
    </div>
    <div class="param">
      <div class="param-name"><label :for="helpId"><b>What it says</b></label></div>
      <div class="param-value"><input :id="helpId" v-model="now.help" type="text" maxlength="200" autocomplete="one-time-code" form="nowhere"></div>
    </div>
    <div class="row ends">
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
      <KeyButton act="doIt" look="main" :unavailable="wrong" @press="keep">{{ was ? 'Keep it so' : 'Add it' }}</KeyButton>
    </div>
  </FormBox>
</template>
