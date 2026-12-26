<script setup lang="ts">
// One artifact of any type: what it is, what it links to, the runs that touched it, and what its
// owner may change of it. Personal's is read-only in a tenant.
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { failureOf, get, inLevel } from '../../api'
import { useChanges } from '../../changes'
import ConfirmBox from '../../components/ConfirmBox.vue'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import TypedForGone from '../../components/TypedForGone.vue'
import LevelDot from '../../components/LevelDot.vue'
import SaidWords from '../../components/SaidWords.vue'
import StatusPill from '../../components/StatusPill.vue'
import GraphCard from '../../graph/GraphCard.vue'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { lookingFor } from '../../looking'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import UnsortedLine from '../inbox/UnsortedLine.vue'
import { InitiativeField } from '../initiatives/load'
import { askUses } from '../pipelines/uses'
import MadeFrom from '../use/MadeFrom.vue'
import { isUsed } from '../use/shapes'
import UseHere from '../use/UseHere.vue'
import { hasPage, openIn } from './address'
import { describing } from './describing'
import DescriptionCard from './DescriptionCard.vue'
import LinksCard from './LinksCard.vue'
import type { ArtifactPage } from './shapes'
import StageField from './StageField.vue'
import SupersedeForm from './SupersedeForm.vue'
import TouchedBy from './TouchedBy.vue'
import { useVisit } from './visit'
import WhereNote from './WhereNote.vue'
import { useWords } from './words'

const props = defineProps<{ level: string; id: string }>()
const name = computed(() => visible(labelOf(props.level)))
const page = shallowRef<ArtifactPage | null>(null)
useKept('artifact', page)
const { failure, now } = usePoll<ArtifactPage>({
  ask: (signal) => get(inLevel(props.level, 'artifacts', props.id), {}, signal),
  got: (answer) => { page.value = answer },
  every: () => 10_000,
  own: 'failure',
})
const gone = computed(() => (failure.value?.code === 'ARTIFACT_NOT_FOUND' ? failure.value : null))
const artifact = computed(() => (gone.value ? null : page.value?.artifact))
useTitle(() => artifact.value?.name)

const words = useWords(props.level)

useVisit(props.level, () => artifact.value?.id)

const personal = computed(() => props.level !== 'personal' && !!artifact.value?.id.startsWith('personal:'))
const bare = computed(() => artifact.value?.id.replace(/^personal:/, '') ?? '')
/** Why nothing of it can be changed here. */
const fixed = computed(() =>
  (personal.value ? `Personal’s is read-only in ${name.value}: open it in Personal` : notActive(props.level)))

const at = computed(() => page.value?.whereabouts)
/** Why nobody makes it active here: what it stands for is not there. */
const lost = computed(() => ({
  there: null, trash: 'It is in the trash: restore it first', gone: 'It is gone for good', away: 'It is not there any more',
}[at.value?.state ?? 'there']))

const { change, making } = useChanges(() => props.level, now)
const superseding = ref(false)
const supersedeButton = useTemplateRef('supersedeButton')
const adding = ref(false)
const addButton = useTemplateRef('addButton')
// a form that is done gives the focus back to what opened it
watch(superseding, (open) => { if (!open) void nextTick(() => supersedeButton.value?.focus()) })
watch(adding, (open) => { if (!open) void nextTick(() => addButton.value?.focus()) })
const to = (status: string, more: object, said: string) =>
  change(['artifacts', artifact.value?.id ?? '', 'status'], { status, ...more }, `${said} (artifacts.set_status).`)
const supersede = (by: { id: string; name: string }) => unlessUsed('Supersede it', async () => {
  if (await to('superseded', { superseded_by: by.id }, `${artifact.value?.name} is superseded by ${by.name}`)) superseding.value = false
})
const active = computed(() => artifact.value?.status === 'active')
const toggleArchive = () => (active.value
  ? unlessUsed('Archive it', () => to('archived', {}, `Archived ${artifact.value?.name}`))
  : to('active', {}, `${artifact.value?.name} is active again`))

// a pipeline finds a query by its name while that is active: the reader hears which run it, first
const asking = shallowRef<{ of: string; said: string; does: string; go: () => unknown } | null>(null)
const looking = ref<string | null>(null)
let here = true
onBeforeUnmount(() => { here = false })
async function unlessUsed(does: string, go: () => unknown): Promise<void> {
  const of = artifact.value
  if (!of || of.type !== 'query') return void await go()
  if (looking.value) return
  looking.value = 'Looking for the pipelines that use it'
  let said: string
  try {
    said = (await askUses(props.level, { query: of.name })).said.join(' ')
  } catch (error) {
    said = `Whether a pipeline uses it is not known: ${failureOf(error).message}.`
  } finally {
    looking.value = null
  }
  if (!here) return
  if (said) asking.value = { of: of.name, said, does, go }
  else await go()
}
function goOn(): void {
  const asked = asking.value
  asking.value = null
  void asked?.go()
}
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
      <span>It was deleted by what made it, or it is of another level. <SaidWords :text="gone.hint ?? ''" /></span>
      <span class="row">
        <TypedForGone :place="describing(level, id, page?.artifact.name)" />
        <RouterLink class="button" :to="pageIn(level, 'artifacts')">See the artifacts of {{ name }}</RouterLink>
        <RouterLink v-if="page" class="button" :to="lookingFor(pageIn(level, 'search'), page.artifact.name.replace(/^personal:/, ''))">Search for its name</RouterLink>
      </span>
    </EmptyState>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <template v-if="artifact">
      <div v-if="personal" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ name }}.</b> Change it at the Personal level: every tenant then sees it as it is there.<template v-if="isUsed(artifact.type)"> To change or run it here, take a copy: that one is {{ name }}’s own.</template></span>
        <RouterLink class="button" :to="pageIn('personal', 'artifacts', bare)">Open in Personal</RouterLink>
        <UseHere v-if="isUsed(artifact.type)" :level="level" :of="artifact" />
      </div>
      <div class="row" data-del>
        <div class="row grow">
          <LevelDot :personal="personal || level === 'personal'" :read-only="personal" />
          <h1>{{ visible(artifact.name) }}</h1>
          <span class="pill is-quiet">{{ visible(artifact.type) }}</span>
          <StatusPill :status="artifact.status" />
        </div>
        <RouterLink v-if="page && hasPage(lost ? { ...artifact, status: 'archived' } : artifact)" class="button" :to="openIn(level, artifact)">Open the {{ artifact.type.replace('_', ' ') }}</RouterLink>
        <KeyButton v-if="!adding" ref="addButton" act="addLink" look="main" :unavailable="fixed" @press="adding = true">Add link</KeyButton>
        <KeyButton v-if="!superseding" ref="supersedeButton" act="supersede" :unavailable="fixed ?? (active ? null : `It is ${artifact.status}`)" @press="superseding = true">Supersede…</KeyButton>
        <KeyButton :act="active ? 'remove' : 'restore'" :unavailable="fixed ?? (active ? null : lost) ?? making ?? looking" @press="toggleArchive">{{ active ? 'Archive' : artifact.status === 'archived' ? 'Unarchive' : 'Make active' }}</KeyButton>
        <KeyButton act="copyLink" @press="copyLink">Copy link</KeyButton>
      </div>
      <UnsortedLine v-if="artifact.unsorted && !personal" :level="level" :of="artifact" :fixed="fixed" :change="change" />
      <WhereNote v-if="at && lost" :level="level" :artifact="artifact" :at="at" />
      <MadeFrom :id="artifact.id" :level="level" />
      <SupersedeForm v-if="superseding" :level="level" :artifact="artifact" @pick="supersede" @cancel="superseding = false" />
      <div class="cards">
        <div class="stack double-card">
          <DescriptionCard :level="level" :artifact="artifact" :fixed="fixed" :change="change" :then="now" />
          <LinksCard v-model:adding="adding" :level="level" :artifact="artifact" :links="page?.links ?? []" :types="words.links" :fixed="fixed" :change="change" />
          <GraphCard :id="artifact.id" :level="level" :name="artifact.name" :links="page?.links ?? null" />
          <TouchedBy :id="artifact.id" :level="level" :name="artifact.name" />
        </div>
        <section class="card" aria-label="Details">
          <h2>Details</h2>
          <InitiativeField v-if="artifact.type !== 'initiative'" :id="artifact.id" :level="level" :page="page" :fixed="fixed" :making="making" :change="change" />
          <StageField :artifact="artifact" :stages="words.stages" :unfinished="page?.unfinished ?? []" :fixed="fixed ?? (active ? null : lost)" :change="change" :making="making" />
          <dl>
            <template v-if="artifact.superseded_by">
              <dt>Superseded by</dt>
              <dd><RouterLink :to="page?.superseded_by ? openIn(level, page.superseded_by) : pageIn(level, 'artifacts', artifact.superseded_by)">{{ visible(page?.superseded_by?.name ?? artifact.superseded_by) }}</RouterLink></dd>
            </template>
            <template v-for="[fact, value] in facts" :key="fact"><dt>{{ fact }}</dt><dd :class="{ mono: fact === 'Id' }">{{ value }}</dd></template>
          </dl>
        </section>
      </div>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the artifact…</p>
    <ConfirmBox v-if="asking" over :title="`${asking.does}: ${visible(asking.of)}?`" keep="Keep it active" :does="asking.does" @keep="asking = null" @act="goOn">
      <span>{{ visible(asking.said) }} A pipeline that runs it fails until the query is active again.</span>
    </ConfirmBox>
  </section>
</template>
