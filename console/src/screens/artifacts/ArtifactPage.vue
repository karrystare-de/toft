<script setup lang="ts">
// One artifact of any type: what it is, what it links to, the runs that touched it, and what its
// owner may change of it. Personal's is read-only in a tenant.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel, post } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import { labelOf, pageIn, start, withQuery } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import { useChanges } from './changes'
import DescriptionCard from './DescriptionCard.vue'
import LinksCard from './LinksCard.vue'
import type { ArtifactPage, Words } from './shapes'
import StageField from './StageField.vue'
import SupersedeForm from './SupersedeForm.vue'
import TouchedBy from './TouchedBy.vue'

const props = defineProps<{ level: string; id: string }>()
const name = computed(() => visible(labelOf(props.level)))
const page = shallowRef<ArtifactPage | null>(null)
useKept('artifact', page)
const { failure, now } = usePoll<ArtifactPage>({
  ask: (signal) => get(inLevel(props.level, 'artifacts', props.id), {}, signal),
  got: (answer) => { page.value = answer },
  every: () => 10_000,
  own: true,
})
const gone = computed(() => (failure.value?.code === 'ARTIFACT_NOT_FOUND' ? failure.value : null))
const artifact = computed(() => (gone.value ? null : page.value?.artifact))
useTitle(() => artifact.value?.name)

const words = shallowRef<Words>({ types: [], stages: [], links: [] })
usePoll<Words>({
  ask: (signal) => get(inLevel(props.level, 'artifacts', 'words'), {}, signal),
  got: (answer) => { words.value = answer },
  every: () => null,
})

// first among the recent ones; a level that can't be changed keeps none, which is no failure
watch(() => artifact.value?.id, (id) => {
  if (id) post(inLevel(props.level, 'artifacts', id, 'visit')).catch(() => undefined)
}, { immediate: true })

const personal = computed(() => props.level !== 'personal' && !!artifact.value?.id.startsWith('personal:'))
const bare = computed(() => artifact.value?.id.replace(/^personal:/, '') ?? '')
/** Why nothing of it can be changed here. */
const fixed = computed(() => {
  if (personal.value) return `Personal’s is read-only in ${name.value}: open it in Personal`
  const status = start.value?.levels.find((one) => one.name === props.level)?.status
  return status && status !== 'active' ? `${name.value} is ${status}: nothing in it can be changed` : null
})

const change = useChanges(() => props.level, now)
const superseding = ref(false)
const supersedeButton = useTemplateRef('supersedeButton')
async function close(): Promise<void> {
  superseding.value = false
  await nextTick()
  supersedeButton.value?.focus()
}
const to = (status: string, more: object, said: string) =>
  change(['artifacts', artifact.value?.id ?? '', 'status'], { status, ...more }, `${said} (artifacts.set_status).`)
async function supersede(by: { id: string; name: string }): Promise<void> {
  if (await to('superseded', { superseded_by: by.id }, `${artifact.value?.name} is superseded by ${by.name}`)) await close()
}
const active = computed(() => artifact.value?.status === 'active')
const toggleArchive = () =>
  active.value ? to('archived', {}, `Archived ${artifact.value?.name}`) : to('active', {}, `${artifact.value?.name} is active again`)
async function copyLink(): Promise<void> {
  const address = window.location.origin + pageIn(props.level, 'artifacts', artifact.value?.id ?? props.id)
  if (await attempt(() => navigator.clipboard.writeText(address))) tell('Copied the link to it.')
}
const facts = computed(() => {
  const of = artifact.value
  if (!of) return []
  return ([
    ['Type', of.type], ['Kind', of.kind], ['Module', of.module],
    ['Level', personal.value ? 'Personal' : labelOf(props.level)], ['Classification', of.classification],
    ['Made in', of.made_in], ['Created', wholeMoment(of.created_at)], ['Updated', wholeMoment(of.updated_at)], ['Id', of.id],
  ] as const).map(([fact, value]) => [fact, visible(value || '–')] as const)
})
</script>

<template>
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'artifacts')">Artifacts</RouterLink><span>›</span>
      <RouterLink v-if="artifact" :to="withQuery(pageIn(level, 'artifacts'), { type: artifact.type })">{{ visible(artifact.type) }}</RouterLink>
      <span v-else class="mono">{{ visible(id) }}</span>
    </div>
    <EmptyState v-if="gone" title="This artifact is not here any more">
      <span>It was deleted by what made it, or it is of another level. {{ visible(gone.hint ?? '') }}</span>
      <span class="row">
        <RouterLink class="button" :to="pageIn(level, 'artifacts')">See the artifacts of {{ name }}</RouterLink>
        <RouterLink v-if="page" class="button" :to="withQuery(pageIn(level, 'search'), { text: page.artifact.name.replace(/^personal:/, '') })">Search for its name</RouterLink>
      </span>
    </EmptyState>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <template v-if="artifact">
      <div v-if="personal" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ name }}.</b> Change it at the Personal level: every tenant then sees it as it is there.</span>
        <RouterLink class="button" :to="pageIn('personal', 'artifacts', bare)">Open in Personal</RouterLink>
        <KeyButton keys="Alt+U" unavailable="Not built yet: take a copy of it into this level">Use here</KeyButton>
      </div>
      <div class="row">
        <div class="row grow">
          <LevelDot :personal="personal || level === 'personal'" :read-only="personal" />
          <h1>{{ visible(artifact.name) }}</h1>
          <span class="pill is-quiet">{{ visible(artifact.type) }}</span>
          <StatusPill :status="artifact.status" />
        </div>
        <KeyButton v-if="!superseding" ref="supersedeButton" keys="Alt+S" :unavailable="fixed ?? (active ? null : `It is ${artifact.status}`)" @press="superseding = true">Supersede…</KeyButton>
        <KeyButton keys="E" :unavailable="fixed" @press="toggleArchive">{{ active ? 'Archive' : 'Make active' }}</KeyButton>
        <KeyButton keys="Alt+C" @press="copyLink">Copy link</KeyButton>
      </div>
      <SupersedeForm v-if="superseding" :level="level" :artifact="artifact" @pick="supersede" @cancel="close" />
      <div class="cards">
        <div class="stack double-card">
          <DescriptionCard :level="level" :artifact="artifact" :fixed="fixed" :change="change" />
          <LinksCard :level="level" :artifact="artifact" :links="page?.links ?? []" :types="words.links" :fixed="fixed" :change="change" />
          <TouchedBy :id="artifact.id" :level="level" />
        </div>
        <section class="card" aria-label="Details">
          <h2>Details</h2>
          <StageField :artifact="artifact" :stages="words.stages" :fixed="fixed" :change="change" />
          <dl>
            <template v-if="artifact.superseded_by">
              <dt>Superseded by</dt>
              <dd><RouterLink :to="pageIn(level, 'artifacts', artifact.superseded_by)">{{ visible(page?.superseded_by?.name ?? artifact.superseded_by) }}</RouterLink></dd>
            </template>
            <template v-for="[fact, value] in facts" :key="fact"><dt>{{ fact }}</dt><dd :class="{ mono: fact === 'Id' }">{{ value }}</dd></template>
          </dl>
        </section>
      </div>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the artifact…</p>
  </section>
</template>
