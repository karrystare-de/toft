<script setup lang="ts">
// What a project is linked to: the designs it implements, its tasks and everything else, by its
// artifact. Its artifact's page adds and removes links.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { pageIn } from '../../levels'
import { inWords, number, visible } from '../../text'
import { endOf } from '../artifacts/address'
import type { ArtifactPage, Link } from '../artifacts/shapes'

const props = defineProps<{ level: string; page: ArtifactPage }>()
const isDesign = (link: Link) => link.end_type === 'document' && link.kind === 'design'
const parts = computed(() => {
  const links = props.page.links.filter(({ end_type: type }) => type !== 'initiative') // it has a field of its own
  return [
    { name: 'Designs it implements', of: links.filter(isDesign), none: 'Linked to no design yet.' },
    { name: 'Tasks', of: links.filter(({ end_type: type }) => type === 'task'), none: 'No task is linked to it.' },
    { name: 'Linked to', of: links.filter((link) => !isDesign(link) && link.end_type !== 'task'), none: 'Nothing else.' },
  ]
})
</script>

<template>
  <div v-for="part in parts" :key="part.name" class="stack part">
    <span class="choices-name bare">{{ part.name }}<span v-if="part.of.length" class="count">{{ number(part.of.length) }}</span></span>
    <div v-for="link in part.of" :key="link.link_id" class="project-link">
      <span class="grow"><RouterLink v-if="link.status !== 'missing'" :to="endOf(level, link)">{{ visible(link.name || link.id) }}</RouterLink><template v-else>{{ visible(link.id) }} is gone</template></span>
      <span class="muted small">{{ link.direction === '<-' ? '← ' : '' }}{{ inWords(link.type) }}</span>
    </div>
    <span v-if="!part.of.length" class="muted">{{ part.none }}</span>
  </div>
  <p class="small"><RouterLink :to="pageIn(level, 'artifacts', page.artifact.id)">Its artifact page</RouterLink> <span class="muted">adds links and tags, and moves its stage.</span></p>
</template>
