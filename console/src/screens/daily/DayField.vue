<script setup lang="ts">
// To another day's log: the day as it is said (`fri`, `11 Dec`), which the server reads and refuses, or
// a press in the small month that opens under the field.
import { nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef } from 'vue'
import { type Failure, failureOf, get, inLevel } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyHint from '../../components/KeyHint.vue'
import { useKey } from '../../keys'
import LogMonth from './LogMonth.vue'
import type { Day } from './shapes'

const props = defineProps<{ level: string; day: Day; addressOf: (day: string) => string }>()
const emit = defineEmits<{ go: [day: string] }>()
const typed = ref('')
const isOpen = ref(false)
const why = shallowRef<Failure | null>(null)
const [place, field, month] = [useTemplateRef('place'), useTemplateRef('field'), useTemplateRef('month')]
useKey(() => 'goToDay', () => { field.value?.focus(); isOpen.value = true }, { does: () => 'To another day' })

function close(): void {
  if (month.value?.hasFocus()) field.value?.focus()
  isOpen.value = false
}
async function intoMonth(): Promise<void> {
  isOpen.value = true
  await nextTick()
  month.value?.focus()
}
/** The focus is elsewhere: a dialog over the page, such as the sheet of keys, gives it back. */
function left({ relatedTarget: to }: FocusEvent): void {
  if (to instanceof Element ? !place.value?.contains(to) && !to.closest('dialog') : document.hasFocus()) isOpen.value = false
}

let asked: AbortController | undefined
onBeforeUnmount(() => asked?.abort())
async function send(): Promise<void> {
  const day = typed.value.trim()
  asked?.abort()
  why.value = null
  if (!day) return
  const { signal } = (asked = new AbortController())
  try {
    const said = await get<Day>(inLevel(props.level, 'daily', 'days'), { day, count: 1 }, signal)
    if (signal.aborted) return
    typed.value = ''
    close()
    emit('go', said.day)
  } catch (error) {
    if (signal.aborted) return
    why.value = failureOf(error)
    isOpen.value = true
  }
}
/** What is typed on is another day than the one that was asked for. */
function another(): void {
  asked?.abort()
  why.value = null
  isOpen.value = true
}
</script>

<template>
  <div ref="place" class="day-goto" @focusout="left">
    <label class="field">
      <input
        ref="field" v-model="typed" type="text" aria-label="Another day" aria-description="The arrow down goes into the month" :aria-invalid="!!why || undefined" placeholder="fri, 11 Dec" maxlength="40"
        autocomplete="one-time-code" form="nowhere" @input="another" @click="isOpen = true" @keydown.enter.prevent="send" @keydown.down.prevent.stop="intoMonth"
      >
      <KeyHint act="goToDay" />
    </label>
    <LogMonth v-if="isOpen" :id="day.id" ref="month" :level="level" :day="day.day" :today="day.today" :address-of="addressOf" @close="close">
      <ErrorBox v-if="why" :issue="why" />
    </LogMonth>
  </div>
</template>
