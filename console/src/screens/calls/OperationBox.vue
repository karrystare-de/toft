<script setup lang="ts">
// The form of an operation, over the page of what it is about: what is about it is filled in and does
// not show. How the call goes is shown with the page's others (`CallsCard.vue`).
import { shallowRef } from 'vue'
import { type Failure, failureOf, get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOpener } from '../../keys'
import { visible } from '../../text'
import type { Form, Values } from '../search/form'
import type { Left } from '../search/left'
import RunForm from '../search/RunForm.vue'
import FormCommand from '../tools/FormCommand.vue'

const props = defineProps<{
  level: string; operation: string; title: string; does: string
  /** What the page fills in: it does not show, and goes with the call. */
  filled: Values
  /** The optional params that show at once. */
  shown?: string[]
  keeps?: Left
}>()
/** `cancel`: it can go, also as a call was started. */
const emit = defineEmits<{ started: [id: string]; cancel: [] }>()
useOpener()
/** How the call goes shows with the page's others: the form is done with it. */
const starts = (id: string) => { emit('started', id); return { came: true } }
const form = shallowRef<Form | null>(null)
const failure = shallowRef<Failure | null>(null)
get<Form>(inLevel(props.level, 'commands', props.operation))
  .then((found) => { form.value = found })
  .catch((error: unknown) => { failure.value = failureOf(error) })
</script>

<template>
  <FormBox :title="visible(title)" @cancel="emit('cancel')">
    <p v-if="form" class="muted">{{ visible(form.help) }}</p>
    <slot />
    <RunForm
      v-if="form" :level="level" :form="form" :at="['commands', operation, 'start']" :filled="filled" fixed :shown="shown" :keeps="keeps" :does="does" :title="title" :starts="starts" in-box
      @cancel="emit('cancel')"
    >
      <template #command="{ typed, show }">
        <FormCommand :level="level" :operation="operation" :usage="form.usage" :typed="typed" :show="show" />
      </template>
    </RunForm>
    <template v-else>
      <ErrorBox v-if="failure" :issue="failure" />
      <p v-else class="muted">Asking for its form…</p>
      <div class="row ends"><KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton></div>
    </template>
  </FormBox>
</template>
