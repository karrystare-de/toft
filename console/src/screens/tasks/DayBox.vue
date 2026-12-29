<script setup lang="ts">
// A day for one task: a press for the days that are meant most, or one that is typed. Why the server
// refused one is said beside it.
import { computed } from 'vue'
import type { Failure } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useForm } from '../../forms'
import DayPick from './DayPick.vue'

const props = defineProps<{
  level: string; title: string
  /** What the day is of, and how a sentence calls that day. */
  of: string; called: string
  give: (day: string, refused: (failure: Failure) => void) => Promise<boolean>
}>()
const emit = defineEmits<{ close: [] }>()
const form = useForm({ level: props.level, form: 'a day', of: props.of, name: props.called, begins: () => ({ day: '' }), close: () => { emit('close') } })
const { now } = form
const giving = computed(() => (form.going ? 'It is being given' : null))
function send(day: string): void {
  if (!day) return
  void form.send(async () => {
    let why: Failure | null = null
    const done = await props.give(day, (failure) => { why = failure })
    return why ?? done
  }, { what: props.called, done: 'given' })
}
</script>

<template>
  <FormBox :title="title" @cancel="emit('close')">
    <slot />
    <KeptHere :form="form" />
    <DayPick v-model="now.day" label="The day it is due" :unavailable="giving" @pick="send" @enter="send" />
    <ErrorBox v-if="form.refused" :issue="form.refused" />
    <div class="row end">
      <KeyButton act="cancel" @press="emit('close')">Leave it as it is</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="giving ?? (now.day.trim() ? null : 'Type a day, or press one')" @press="send(now.day.trim())">Give it this day</KeyButton>
    </div>
  </FormBox>
</template>
