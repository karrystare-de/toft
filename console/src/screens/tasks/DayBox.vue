<script setup lang="ts">
// A day for one task: a press for the days that are meant most, or one that is typed. Why the server
// refused one is said beside it.
import { ref, shallowRef } from 'vue'
import type { Failure } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import DayPick from './DayPick.vue'
import { type Task, titleOf } from './tasks'

const props = defineProps<{ task: Task; give: (task: Task, day: string, refused: (failure: Failure) => void) => Promise<boolean> }>()
const emit = defineEmits<{ close: [] }>()
const typed = ref('')
const why = shallowRef<Failure | null>(null)
const giving = ref<string | null>(null)
async function send(day: string): Promise<void> {
  if (giving.value || !day) return
  giving.value = 'It is being given'
  why.value = null
  const done = await props.give(props.task, day, (failure) => { why.value = failure })
  giving.value = null
  if (done) emit('close')
}
</script>

<template>
  <FormBox :title="`Give “${titleOf(task)}” a day`" @cancel="emit('close')">
    <DayPick label="The day it is due" :unavailable="giving" @pick="send" @type="typed = $event" @enter="send" />
    <ErrorBox v-if="why" :issue="why" />
    <div class="row end">
      <KeyButton act="cancel" @press="emit('close')">Leave it as it is</KeyButton>
      <KeyButton act="confirm" look="main" :unavailable="giving ?? (typed ? null : 'Type a day, or press one')" @press="send(typed)">Give it this day</KeyButton>
    </div>
  </FormBox>
</template>
