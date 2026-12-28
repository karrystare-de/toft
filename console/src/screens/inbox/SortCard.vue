<script setup lang="ts">
// What becomes of the capture that the reader is at, or of all that are ticked: its kind, the
// initiative it belongs to and one link, with what is suggested picked. Nothing is filed before its key.
import { computed, ref } from 'vue'
import ChoiceRow from '../../components/ChoiceRow.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import { visible } from '../../text'
import type { Capture, Sorted } from './shapes'
import SortPart from './SortPart.vue'
import SortWords from './SortWords.vue'
import { a, AS_IT_IS, AT_ONCE, canBeOther, many, type Pick, placeOf, SUGGESTED, would } from './sorting'
import { useWords } from './saying'

const props = defineProps<{
  level: string
  /** The one the reader is at; or those that are ticked. */
  captures: Capture[]; several: boolean
  /** Which it is of those that show: `2 of 6`. */
  place: string
  kinds: string[]; making: string | null
  /** Why nothing here can be filed. */
  fixed: string | null
  /** What a dry run said of those that are ticked. */
  said: Sorted | null
  /** For one whose row this is in, which says what it is: a form that Cancel closes. Its key files it while
   * this says so. */
  inRow?: () => boolean
}>()
const pick = defineModel<Pick>({ required: true })
const emit = defineEmits<{ file: []; skip: []; remove: []; dry: []; none: [] }>()

const one = computed(() => (props.several ? undefined : props.captures[0]))
const as = computed({ get: () => pick.value.as, set: (kind) => { pick.value = { ...pick.value, as: kind } } })
const choices = computed(() => {
  const own = one.value ? [one.value.kind] : [SUGGESTED, AS_IT_IS]
  return [...new Set([...props.several ? own : [], 'task', ...props.kinds, ...own])].map((kind) => ({ value: kind, label: kind }))
})
const suggestion = computed(() => (one.value?.suggested && one.value.why ? `Suggested: ${a(one.value.suggested)}, as ${one.value.why}.` : null))
const stays = computed(() => (one.value && !canBeOther(one.value) ? `${one.value.type === 'task' ? 'A task stays a task' : 'A file stays a file'}: its own page changes it.${one.value.status && !props.inRow ? ` This one is ${one.value.status}: Delete only takes it out of the Inbox.` : ''}` : null))

const words = useWords(() => props.level, one, () => pick.value)
const part = (name: 'initiative' | 'about') => computed({ get: () => pick.value[name], set: (named) => { pick.value = { ...pick.value, [name]: named } } })
const [initiative, about] = [part('initiative'), part('about')]
// what is typed in their fields, while none is picked there
const [asInitiative, asAbout] = [ref(''), ref('')]
const unpicked = computed(() => {
  const [text, what] = asInitiative.value ? [asInitiative.value, 'initiative'] : [asAbout.value, 'link']
  return text ? `“${visible(text)}” is typed as the ${what}, and none is picked. Pick one, or Esc leaves it.` : null
})
const stopped = computed(() => props.fixed ?? props.making ?? (props.captures.length > AT_ONCE ? `At most ${AT_ONCE} at once` : null))
const ending = computed(() => [...words.ending.value, pick.value.initiative && `in ${visible(pick.value.initiative.name)}`, pick.value.about && `linked to ${visible(pick.value.about.name)}`].filter(Boolean).map((words) => `, ${words as string}`).join(''))
</script>

<template>
  <component :is="inRow ? 'section' : 'aside'" class="sort-card card" :aria-label="several ? 'Sort those that are ticked' : 'Sort this capture'">
    <div v-if="!inRow" class="row sort-head">
      <h2 class="grow">{{ several ? `Sort ${many(captures.length, 'capture')}` : 'Sort this capture' }}</h2>
      <span class="muted small">{{ place }}</span>
    </div>
    <div v-if="one" class="stack tight">
      <b v-if="!inRow" class="sort-name">{{ visible(one.name) }}</b>
      <span v-if="!inRow" class="muted small">Captured <TimeOf :at="one.captured" /> as {{ a(one.kind) }}</span>
      <span v-if="!stays" class="small">{{ suggestion ?? 'Nothing is suggested for it: it stays what it is, unless you pick a kind.' }}</span>
    </div>
    <span v-if="stays" class="muted small">{{ stays }}</span>
    <ChoiceRow v-else v-model="as" name="Kind" act="kind" chips named :choices="choices" />
    <SortWords v-if="one" :key="one.id" v-model="pick" :level="level" :read-day="words.readDay.value" :is-document="words.isDocument.value" :is-task="words.isTask.value" :title="words.title.value" :due="words.due.value" :tags="words.tags.value" :fixed="fixed" />
    <SortPart v-model="initiative" v-model:typed="asInitiative" :level="level" :of="one?.id ?? ''" name="Initiative" label="Part of its name" act="initiative" :opens="initiative ? 'Another initiative…' : 'Put it in an initiative…'" leaves="Not in" type="initiative" own :fixed="fixed" />
    <SortPart v-model="about" v-model:typed="asAbout" :level="level" :of="one?.id ?? ''" name="Link" label="What it is about" act="addLink" opens="Add link" leaves="No link to" :except="one?.id" :fixed="fixed" />
    <div class="stack sort-ends">
      <span v-if="unpicked" class="small warnings" role="status">{{ unpicked }}</span>
      <span v-else-if="one" class="small">Files it as <b>{{ a(as) }}</b> in {{ placeOf(as) }}{{ ending }}.</span>
      <span v-else class="small">Files each <b>{{ as === SUGGESTED || as === AS_IT_IS ? as : `as ${a(as)}` }}</b>{{ ending }}.</span>
      <div class="row">
        <KeyButton act="fileIt" look="main" :key-when="inRow" :unavailable="stopped ?? unpicked" @press="emit('file')">{{ several ? 'File them' : 'File it' }}</KeyButton>
        <KeyButton v-if="several" act="dryRun" :unavailable="stopped ?? unpicked" @press="emit('dry')">See what would change</KeyButton>
        <KeyButton v-else-if="inRow" act="cancel" @press="emit('skip')">Cancel</KeyButton>
        <KeyButton v-else act="next" @press="emit('skip')">Skip</KeyButton>
        <KeyButton v-if="!inRow" act="remove" look="danger" :unavailable="stopped" @press="emit('remove')">{{ several ? 'Delete them' : 'Delete' }}</KeyButton>
        <KeyButton v-if="several" act="pickNone" @press="emit('none')">Select none</KeyButton>
      </div>
    </div>
    <div v-if="said" class="stack" role="status">
      <div>
        <span class="pill is-dry_run">dry run</span>{{ ' ' }}
        <b>{{ many(said.changed, 'capture') }} would be filed{{ said.left ? `, ${said.left} would stay` : '' }}.</b> Nothing is changed yet.
      </div>
      <ul class="would">
        <li v-for="each in said.captures" :key="each.id"><span>{{ visible(each.name) || 'One that is gone' }}</span><span :class="{ muted: !each.changes }">{{ would(each) }}</span></li>
      </ul>
    </div>
  </component>
</template>
