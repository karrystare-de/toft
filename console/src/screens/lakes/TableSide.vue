<script setup lang="ts">
// Beside a table: what it is linked to, the pipelines, saved queries and contracts that use it, and where
// it is kept.
// Each is asked for once: the runs that wrote it are its history's to say.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { labelOf, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { openIn, openNamed } from '../artifacts/address'
import UsedIn from '../pipelines/UsedIn.vue'
import { useUses } from '../pipelines/uses'
import type { Link, Table } from './shapes'

const props = defineProps<{ level: string; table: Table }>()
const links = shallowRef<Link[] | null>(null)
usePoll<Link[]>({
  ask: async (signal) => {
    const artifact = props.table.artifact_id
    return artifact ? (await get<{ links: Link[] }>(inLevel(props.level, 'lakes', 'table', props.table.table, 'links'), { artifact }, signal)).links : []
  },
  got: (answer) => { links.value = answer },
  every: () => null,
  whenShown: true,
  key: () => [props.table.artifact_id, props.table.version].join(' '),
})
const { uses, failure } = useUses(props.level, { table: props.table.table })
const parts = computed(() => [
  { title: 'Where it comes from', none: 'It is linked to nothing. Its history has the runs that wrote it.', links: links.value?.filter(({ out }) => out) },
  { title: 'What uses it', none: [uses.value?.pipelines, uses.value?.may, uses.value?.queries, uses.value?.contracts].some((of) => of?.length) ? '' : 'Nothing is linked to it yet.', links: links.value?.filter(({ out }) => !out), pipelines: true },
])
const theirs = computed(() => props.table.level !== props.level)
/** As this level names it: an id of personal's, read from a tenant, has `personal:` before it. */
const artifact = computed(() => {
  const id = props.table.artifact_id
  return id && theirs.value ? `personal:${id.replace(/^personal:/, '')}` : id
})
const opened = (link: Link) => openIn(props.level, theirs.value && !link.id.startsWith('personal:') ? { ...link, id: `personal:${link.id}` } : link)
</script>

<template>
  <section class="card" aria-label="Links and place">
    <template v-for="part in parts" :key="part.title">
      <h2>{{ part.title }}</h2>
      <UsedIn v-if="part.pipelines" :level="level" what="table" :uses="uses" :failed="!!failure" none="No pipeline reads or writes it." />
      <ul v-if="part.links?.length" class="linked-to">
        <li v-for="link in part.links" :key="link.id + link.link">
          <RouterLink :to="opened(link)">{{ visible(link.name) }}</RouterLink>
          <span class="muted small">{{ link.type.replace('_', ' ') }} · {{ link.link.replaceAll('_', ' ') }}</span>
        </li>
      </ul>
      <p v-else-if="!part.links || part.none" class="muted small">{{ part.links ? part.none : '…' }}</p>
    </template>
    <dl>
      <dt>Scope</dt><dd><RouterLink class="mono" :to="openNamed(level, 'scope', theirs ? `personal:${table.scope}` : table.scope)">{{ visible(table.scope) }}</RouterLink></dd>
      <dt>Level</dt><dd>{{ visible(labelOf(table.level)) }}</dd>
      <dt>Artifact</dt>
      <dd><RouterLink v-if="artifact" class="mono" :to="pageIn(level, 'artifacts', artifact)">{{ visible(artifact) }}</RouterLink><template v-else>none: toft dataset doctor --repair makes one</template></dd>
    </dl>
  </section>
</template>
