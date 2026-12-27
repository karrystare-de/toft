<script setup lang="ts">
// The links of the text that lead nowhere, each with its sentence, why, and what may stand there
// instead.
import { useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import PlaceLines from '../../components/PlaceLines.vue'
import { followLost } from '../../focus'
import { inWords, visible } from '../../text'
import { openIn } from '../artifacts/address'
import type { BrokenOf } from './broken'
import { type Broken, type Fix, goneIs } from './shapes'

const props = defineProps<{ level: string; broken: BrokenOf; fixed: string | null }>()
const { found, failure, fix, make, makingNote, isRestorable, restore, makingOf, show } = props.broken
const box = useTemplateRef('box')
// the one that was fixed is gone, and what had the focus with it: the next one is where it was
const rows = () => [...box.value?.querySelectorAll('li') ?? []]
let pressed = 0
function put(place: Broken, one: Fix): void {
  pressed = Math.max(rows().findIndex((row) => row.contains(window.document.activeElement)), 0)
  fix(place, one)
}
followLost(found, () => {
  const row = rows()[pressed] ?? rows().at(-1)
  return row?.querySelector<HTMLElement>('.button.small') ?? row?.querySelector('button') ?? window.document.querySelector<HTMLElement>('.document-panel .segment[aria-current]')
})
const nameOf = ({ name, section }: Pick<Fix, 'name' | 'section'>) => visible(name.replace(/^personal:/, '')) + (section ? ` › ${visible(section)}` : '')
const about = ({ kind, type, level }: Fix) => inWords(kind ?? type) + (level === 'personal' && props.level !== 'personal' ? ' · Personal' : '')
</script>

<template>
  <ErrorBox v-if="failure" :issue="failure" />
  <section v-if="found?.places.length" ref="box" class="broken-links" aria-label="Broken links">
    <p class="small"><b>{{ found.places.length + found.more === 1 ? 'A link of this text leads' : `${found.places.length + found.more} links of this text lead` }} nowhere.</b> <span v-if="!fixed" class="muted">What you press is put in its place. Ctrl+Z takes it back.</span></p>
    <ul class="backlinks">
      <li v-for="place in found.places" :key="`${place.line} ${place.letter}`">
        <PlaceLines :places="[place]" :times="1" />
        <span class="row tight small">
          <span class="grow">
            <template v-if="place.why === 'nobody'">{{ place.link.startsWith('!') ? 'The library has no file of that name.' : 'Nothing has that name here.' }}</template>
            <template v-else-if="place.of && place.why === 'trash'"><RouterLink :to="openIn(level, place.of)">{{ visible(place.of.name) }}</RouterLink> {{ goneIs(place.of.type) }}.</template>
            <template v-else-if="place.of"><RouterLink :to="openIn(level, place.of)">{{ visible(place.of.name) }}</RouterLink> has no section “{{ visible(place.section ?? '') }}” any more.</template>
          </span>
          <KeyButton alike look="link" @press="show(place)">line {{ place.line }}</KeyButton>
        </span>
        <span v-if="!fixed && (place.fixes.length || place.new || isRestorable(place))" class="row tight">
          <KeyButton v-if="place.of && isRestorable(place)" alike small :unavailable="makingOf(place.of.id)" @press="restore(place.of)">Restore “{{ visible(place.of.name) }}”</KeyButton>
          <KeyButton v-for="one in place.fixes" :key="one.link" alike small @press="put(place, one)">{{ nameOf(one) }} <span class="muted">{{ about(one) }}</span><span class="hidden"> in its place, line {{ place.line }}</span></KeyButton>
          <KeyButton v-if="place.new" alike small :unavailable="makingNote(place.new)" @press="make(place.new)">New note “{{ visible(place.new) }}”</KeyButton>
        </span>
      </li>
    </ul>
    <p v-if="found.more" class="muted small">These are the first {{ found.places.length }}. Fix some, and the next ones show.</p>
  </section>
</template>
