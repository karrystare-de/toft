<script setup lang="ts">
// What becomes of the capture that the reader is at, or of all that are ticked: its kind, the
// initiative it belongs to and one link, with what is suggested picked. Nothing is filed before its key.
import { computed, nextTick, ref, useTemplateRef } from 'vue'
import ChoiceRow from '../../components/ChoiceRow.vue'
import KeyButton from '../../components/KeyButton.vue'
import { visible } from '../../text'
import { ago } from '../../time'
import PickOne from '../initiatives/PickOne.vue'
import type { Capture, Sorted } from './shapes'
import { a, AS_IT_IS, AT_ONCE, canBeOther, many, type Named, type Pick, placeOf, SUGGESTED, would } from './sorting'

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
const stays = computed(() => (one.value && !canBeOther(one.value) ? `${one.value.type === 'task' ? 'A task stays a task' : 'A file stays a file'}: its own page changes it.${one.value.status ? ` This one is ${one.value.status}: Delete only takes it out of the Inbox.` : ''}` : null))

type Part = 'initiative' | 'about'
const picking = ref<Part | null>(null)
const buttons = { initiative: useTemplateRef('toInitiative'), about: useTemplateRef('toAbout') }
async function put(part: Part, named: Named | null): Promise<void> {
  pick.value = { ...pick.value, [part]: named }
  await close(part)
}
async function close(part: Part): Promise<void> {
  picking.value = null
  await nextTick()
  buttons[part].value?.focus()
}
const stopped = computed(() => props.fixed ?? props.making ?? (props.captures.length > AT_ONCE ? `At most ${AT_ONCE} at once` : null))
const ending = computed(() => [pick.value.initiative && `in ${visible(pick.value.initiative.name)}`, pick.value.about && `linked to ${visible(pick.value.about.name)}`].filter(Boolean).map((words) => `, ${words as string}`).join(''))
</script>

<template>
  <aside class="sort-card card" :aria-label="several ? 'Sort those that are ticked' : 'Sort this capture'">
    <div class="row sort-head">
      <h2 class="grow">{{ several ? `Sort ${many(captures.length, 'capture')}` : 'Sort this capture' }}</h2>
      <span class="muted small">{{ place }}</span>
    </div>
    <div v-if="one" class="stack tight">
      <b class="sort-name">{{ visible(one.name) }}</b>
      <span class="muted small">Captured {{ ago(one.captured) }} as {{ a(one.kind) }}</span>
      <span v-if="!stays" class="small">{{ suggestion ?? 'Nothing is suggested for it: it stays what it is, unless you pick a kind.' }}</span>
    </div>
    <span v-if="stays" class="muted small">{{ stays }}</span>
    <ChoiceRow v-else v-model="as" name="Kind" act="kind" chips named :choices="choices" />
    <div class="stack part" role="group" aria-label="Initiative">
      <span class="choices-name bare">Initiative</span>
      <div v-if="pick.initiative" class="belongs">
        <span class="grow">{{ visible(pick.initiative.name) }}</span>
        <KeyButton alike look="bare" :label="`Not in ${visible(pick.initiative.name)}`" @press="put('initiative', null)">×</KeyButton>
      </div>
      <PickOne v-if="picking === 'initiative'" :level="level" :making="null" label="Part of its name" does="Put it in" none="Pick an initiative" type="initiative" own @pick="put('initiative', $event)" @cancel="close('initiative')" />
      <div v-else><KeyButton ref="toInitiative" act="initiative" small :unavailable="fixed" @press="picking = 'initiative'">{{ pick.initiative ? 'Another one…' : 'Put it in one…' }}</KeyButton></div>
    </div>
    <div class="stack part" role="group" aria-label="Link">
      <span class="choices-name bare">Link</span>
      <div v-if="pick.about" class="belongs">
        <span class="grow">{{ visible(pick.about.name) }}</span>
        <KeyButton alike look="bare" :label="`No link to ${visible(pick.about.name)}`" @press="put('about', null)">×</KeyButton>
      </div>
      <PickOne v-if="picking === 'about'" :level="level" :making="null" label="What it is about" does="Link it" none="Pick what it is about" :except="one?.id" @pick="put('about', $event)" @cancel="close('about')" />
      <div v-else><KeyButton ref="toAbout" act="addLink" small :unavailable="fixed" @press="picking = 'about'">Add link</KeyButton></div>
    </div>
    <div class="stack sort-ends">
      <span v-if="one" class="small">Files it as <b>{{ a(as) }}</b> in {{ placeOf(as) }}{{ ending }}.</span>
      <span v-else class="small">Files each <b>{{ as === SUGGESTED || as === AS_IT_IS ? as : `as ${a(as)}` }}</b>{{ ending }}.</span>
      <div class="row">
        <KeyButton act="fileIt" look="main" :unavailable="stopped" @press="emit('file')">{{ several ? 'File them' : 'File it' }}</KeyButton>
        <KeyButton v-if="several" act="dryRun" :unavailable="stopped" @press="emit('dry')">See what would change</KeyButton>
        <KeyButton v-else act="next" @press="emit('skip')">Skip</KeyButton>
        <KeyButton act="remove" look="danger" :unavailable="stopped" @press="emit('remove')">{{ several ? 'Delete them' : 'Delete' }}</KeyButton>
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
  </aside>
</template>
