<script setup lang="ts">
// One answer of the form of a new pipeline: a field that offers the names there are, what is wrong
// with it, with a button for each name that would do, and else what is known of it (the slot).
import { computed, useId, watch } from 'vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import NameOptions from '../../components/NameOptions.vue'
import { visible } from '../../text'
import { useNames } from '../search/names'
import type { Param, Problem } from './newone'

const props = defineProps<{
  level: string
  param: Param
  /** What stands in it while it is empty. */
  such: string
  problem?: Problem
  /** Whether it offers the names there are. */
  offers?: boolean
  /** The scope that a file is in: another one has other files. */
  scope?: string
  /** Its name stands beside it, not in the form's own column. */
  within?: boolean
}>()
const value = defineModel<string>({ required: true })
const emit = defineEmits<{ names: [names: string[]] }>()
const id = useId()
const { names, suggest } = useNames(() => (props.offers
  ? { level: props.level, operation: 'pipeline.new', field: props.param, given: props.scope ? { scope: props.scope } : {} } : null))
/** Without Personal's in a tenant: a pipeline of it reads none of them. */
const own = computed(() => names.value?.filter((name) => !name.startsWith('personal:')) ?? null)
watch(own, (found) => { if (found) emit('names', found) })
watch(() => props.scope, () => suggest(value.value, 150))
if (props.offers && props.within) suggest(value.value) // what there is, before anyone is at it
function type(text: string): void {
  value.value = text
  suggest(text, 150)
}
</script>

<template>
  <div :class="within ? 'new-pipeline-in' : 'param'">
    <div class="param-name"><label :for="id"><b v-if="!within">{{ param }}</b><span v-else class="muted small">{{ param }}</span></label><slot name="name" /></div>
    <div class="param-value">
      <input
        :id="id" type="text" :value="value" maxlength="1000" autocomplete="one-time-code" form="nowhere" autocapitalize="none" spellcheck="false" :placeholder="such"
        :list="offers ? `${id}-names` : undefined" :data-param="param" :aria-describedby="`${id}-says`" :aria-invalid="!!problem"
        @focus="suggest(value)" @input="type(($event.target as HTMLInputElement).value)"
      >
      <NameOptions v-if="offers" :id="`${id}-names`" :names="own ?? []" />
      <div :id="`${id}-says`" class="new-pipeline-says">
        <ErrorBox v-if="problem" :issue="problem">
          <div v-if="problem.use.length" class="row tight">This would do: <KeyButton v-for="one in problem.use" :key="one" alike small @press="type(one)">Use {{ visible(one) }}</KeyButton></div>
        </ErrorBox>
        <slot v-else />
      </div>
    </div>
  </div>
</template>
