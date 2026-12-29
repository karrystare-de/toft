<script setup lang="ts">
// The places where other texts say this document's name in plain words, each with its sentence and a
// button that makes it a link.
import { useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import PlaceLines from '../../components/PlaceLines.vue'
import { followLost } from '../../focus'
import { number, visible } from '../../text'
import { openIn } from '../artifacts/address'
import type { PlainWords, Saying } from './shapes'
import type { UnlinkedOf } from './unlinked'

const props = defineProps<{ level: string; unlinked: UnlinkedOf }>()
const { found, link, making } = props.unlinked
const pageOf = ({ id, kind }: Saying) => openIn(props.level, { id, type: 'document', kind })
const box = useTemplateRef('box')
const buttons = () => [...box.value?.querySelectorAll('button') ?? []]
let pressed = 0
function press(text: Saying, place: PlainWords): void {
  pressed = Math.max(buttons().findIndex((one) => one === window.document.activeElement), 0)
  void link(text, place)
}
// the place that was linked is gone, and what had the focus with it: the next one is where it was
followLost(found, () => buttons()[pressed] ?? buttons().at(-1) ?? window.document.querySelector<HTMLElement>('.document-panel .segment[aria-current]'))
const said = ({ before, words, after }: PlainWords) => [{ before, link: words, after }]
</script>

<template>
  <p v-if="!found" class="muted small">Looking for texts that say its name…</p>
  <p v-else-if="found.why === 'no_letters'" class="muted small">Its name has no letter, as a day’s log. Texts say such a name without meaning it, so nobody looks for it.</p>
  <p v-else-if="found.why === 'another'" class="muted small">Another document has this name, and a link by it leads there. Give one of them another title, and the places are here.</p>
  <template v-else>
    <p v-if="found.documents.length" class="muted small">Texts that say this document’s name in plain words, as they are now. One that is linked is among its backlinks and in the graph.</p>
    <p v-else class="muted small">No other text says it in plain words{{ found.more ? ', of those that changed last' : '' }}.</p>
    <ul v-if="found.documents.length" ref="box" class="backlinks unlinked">
      <li v-for="text in found.documents" :key="text.id">
        <span class="row tight">
          <RouterLink class="grow" :to="pageOf(text)">{{ visible(text.title) }}</RouterLink>
          <span class="muted small">{{ visible(text.kind) }}</span>
        </span>
        <div v-for="(place, at) in text.places" :key="place.start" class="row tight">
          <div class="grow"><PlaceLines :places="said(place)" :times="1" /></div>
          <KeyButton v-if="!found.read_only" alike small :unavailable="making(text, place)" @press="press(text, place)">Link it<span class="hidden"> in {{ visible(text.title) }}{{ at ? `, ${at + 1}` : '' }}</span></KeyButton>
        </div>
        <p v-if="text.more" class="muted small">and {{ number(text.more) }} more {{ text.more === 1 ? 'time' : 'times' }} in it</p>
      </li>
    </ul>
    <p v-if="found.more && found.documents.length" class="muted small">Only the texts that changed last are here. Link some, and the next ones show.</p>
  </template>
</template>
