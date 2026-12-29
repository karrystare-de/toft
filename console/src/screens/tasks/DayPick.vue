<script setup lang="ts">
// A day for many tasks: a press for the days that are meant most, or one that is typed. Each is the
// word that the server reads, so a day is worked out in one place.
import KeyButton from '../../components/KeyButton.vue'

const props = defineProps<{
  label: string
  /** Why none can be given now. */
  unavailable: string | null
  /** The one that is picked, where a press only picks it. */
  picked?: string
  /** `No date` too. */
  none?: boolean
}>()
const emit = defineEmits<{
  /** One of the days was pressed. */
  pick: [day: string]
  /** What the field has now. */
  type: [day: string]
  /** Enter, with a day in the field. */
  enter: [day: string]
}>()
const DAYS = [['Today', 'today'], ['Tomorrow', 'tomorrow'], ['Next Monday', 'next week'], ['No date', 'none']] as const
const typed = defineModel<string>({ default: '' })
if (!typed.value && !DAYS.some(([, day]) => day === props.picked)) typed.value = props.picked ?? '' // one that was typed shows again
function press(day: string): void {
  typed.value = ''
  emit('pick', day)
}
function enter(event: Event): void {
  const day = (event.target as HTMLInputElement).value.trim()
  if (day && !props.unavailable) emit('enter', day)
}
</script>

<template>
  <div class="row tight" role="group" :aria-label="label">
    <KeyButton v-for="[name, day] in DAYS.filter(([, day]) => none || day !== 'none')" :key="day" alike small look="chip" :current="picked === day" :unavailable="unavailable" @press="press(day)">{{ name }}</KeyButton>
    <input v-model="typed" type="text" class="line day" :aria-label="`${label}: another day`" placeholder="24 Dec, fri" maxlength="40" autocomplete="one-time-code" form="nowhere" @input="emit('type', typed.trim())" @keydown.enter.prevent="enter">
  </div>
</template>
