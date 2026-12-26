<script setup lang="ts">
// What is on now and what comes next today, with the two things one does then: join it, and write its
// notes. While an entry of the week has the focus, their keys are that one's (`WeekGrid.vue`).
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import { longDay, shortDay } from '../../days'
import { visible } from '../../text'
import { isPersonals, titleOf } from '../tasks/tasks'
import { nextOf } from './schedule'
import type { Entry, RowKeys } from './shapes'

const props = defineProps<{ level: string; entries: Entry[]; /** The moment the server said them. */ now: string; stopped: string | null; /** Which of the two keys an entry of the week has now. */ taken: RowKeys }>()
const emit = defineEmits<{ open: [one: Entry]; join: [one: Entry]; notes: [one: Entry] }>()
const SOON = 10 * 60_000 // ms: what begins by then is what one gets ready for
const today = computed(() => props.now.slice(0, 10))
const found = computed(() => nextOf(props.entries, props.now))
/** The one that the buttons are for. */
const main = computed(() => {
  const { on, next } = found.value
  return next && (!on || Date.parse(next.start) - Date.parse(props.now) <= SOON) ? next : on
})
const ends = (one: Entry) => `${one.until === '00:00' ? '24:00' : one.until}${one.last_day === today.value ? '' : ` on ${shortDay(one.last_day, today.value)}`}`
const lines = computed(() => [
  ...(found.value.on ? [{ one: found.value.on, before: 'on now:', after: `until ${ends(found.value.on)}` }] : []),
  ...(found.value.next ? [{ one: found.value.next, before: 'next is', after: `at ${found.value.next.at}${found.value.next.length ? `, for ${found.value.next.length}` : ''}` }] : []),
])
</script>

<template>
  <div class="muted next-up">
    <span>{{ longDay(today) }}, {{ now.slice(11, 16) }}</span>
    <span v-if="!lines.length"> · nothing more today</span>
    <template v-for="{ one, before, after } in lines" :key="before">
      <span> · {{ before }} <KeyButton alike look="link" @press="emit('open', one)">{{ titleOf(one) }}</KeyButton> {{ after }}</span>
      <template v-if="one === main">
        <KeyButton v-if="one.join && taken.join" alike small :label="`Join “${titleOf(one)}”: ${visible(one.join)}`" @press="emit('join', one)">Join</KeyButton>
        <KeyButton v-else-if="one.join" act="join" small :label="`Join “${titleOf(one)}”: ${visible(one.join)}`" @press="emit('join', one)">Join <KeyHint act="join" /></KeyButton>
        <template v-if="isPersonals(one) && level !== 'personal'" />
        <KeyButton v-else-if="taken.notes" alike small :unavailable="one.document ? null : stopped" @press="emit('notes', one)">Notes</KeyButton>
        <KeyButton v-else act="intoNotes" small :unavailable="one.document ? null : stopped" @press="emit('notes', one)">Notes</KeyButton>
      </template>
    </template>
  </div>
</template>
