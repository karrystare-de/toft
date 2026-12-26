<script setup lang="ts">
// Which documents show a file or name it, and the text around each place.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import { visible } from '../../text'
import { openIn } from '../artifacts/address'
import type { Link } from '../artifacts/shapes'
import { bareOf, counted, type LibraryFile } from './shapes'

const PAGE = 20
const props = defineProps<{ level: string; file: LibraryFile; links: readonly Link[]; /** The file's text has the key that shows more. */ keyless: boolean }>()
const limit = ref(PAGE)
const uses = computed(() => props.file.uses)
const kindOf = (id: string) => props.links.find((link) => link.id === id)?.kind ?? 'document'
</script>

<template>
  <section class="card uses" aria-label="Documents">
    <h2>{{ uses.length ? `${counted(uses.length, 'document')} ${uses.length === 1 ? 'names' : 'name'} it` : 'No document names it' }}</h2>
    <div v-for="use in uses.slice(0, limit)" :key="use.id" class="use">
      <div class="row tight">
        <LevelDot :personal="level === 'personal' || use.id.startsWith('personal:')" />
        <RouterLink class="strong" :to="openIn(level, { ...use, type: 'document' })">{{ visible(bareOf(use.title)) }}</RouterLink>
        <span class="muted small">{{ visible(kindOf(use.id)) }} · {{ use.shows ? 'shows it' : 'names it' }}</span>
        <StatusPill v-if="use.status !== 'active'" :status="use.status" />
      </div>
      <p v-for="(place, at) in use.places" :key="at">{{ visible(place.before) }}<mark>{{ visible(place.link) }}</mark>{{ visible(place.after) }}</p>
      <p v-if="use.times > use.places.length" class="muted small">and {{ use.times - use.places.length }} more {{ use.times - use.places.length === 1 ? 'time' : 'times' }} in it</p>
    </div>
    <KeyButton v-if="uses.length > limit" v-bind="keyless ? { alike: true as const } : { act: 'showMore' as const }" small @press="limit += 10 * PAGE">Show more ({{ uses.length - limit }})</KeyButton>
    <p v-if="!uses.length && file.status !== 'trashed' && file.embed" class="muted">Paste <code>{{ visible(file.embed) }}</code> into a document, and the file shows there.</p>
    <p v-if="level === 'personal'" class="muted small">Documents of tenants are not counted: Personal reads no tenant.</p>
  </section>
</template>
