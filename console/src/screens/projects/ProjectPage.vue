<script setup lang="ts">
// One project: where it stands, its README and its files, what it is linked to, and what toft does
// with it. Looking runs none of its code and records no run; each button is a run whose log shows
// here as it is written, also when the page was left meanwhile.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { useChanges } from '../../changes'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import StagePill from '../../components/StagePill.vue'
import { notActive, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import type { ArtifactPage } from '../artifacts/shapes'
import PinButton from '../artifacts/PinButton.vue'
import { useVisit } from '../artifacts/visit'
import { type Call, useCalls } from '../calls/calls'
import CallsCard from '../calls/CallsCard.vue'
import DryRunBox from '../calls/DryRunBox.vue'
import OperationBox from '../calls/OperationBox.vue'
import InitiativeField from '../initiatives/InitiativeField.vue'
import { useLeft } from '../search/left'
import ActionsCard from './ActionsCard.vue'
import type { Started } from './acts'
import FilesCard from './FilesCard.vue'
import LinksCard from './LinksCard.vue'
import ReadmeCard from './ReadmeCard.vue'
import SecretsCard from './SecretsCard.vue'
import type { Project } from './shapes'
import StandingCard from './StandingCard.vue'
import { toldOf } from './words'

const props = defineProps<{ level: string; name: string }>()
const page = shallowRef<Project | null>(null)
useKept('project', page)
const { failure, warnings, now } = usePoll<Project>({
  ask: (signal) => get(inLevel(props.level, 'projects', 'project', props.name), {}, signal),
  got: (answer) => { page.value = answer },
  every: () => 10_000,
  whenShown: true, // it was worked on in VS Code meanwhile
  own: 'all',
})
const GONE = ['SCOPE_NOT_FOUND', 'NOT_A_PROJECT', 'SCOPE_FOLDER_MISSING']
const gone = computed(() => (failure.value && GONE.includes(failure.value.code) ? failure.value : null))
useTitle(() => page.value?.scope)
const visit = useVisit(props.level, () => page.value?.id)

const artifact = shallowRef<ArtifactPage | null>(null)
useKept('artifact', artifact)
const { now: askArtifact } = usePoll<ArtifactPage | null>({
  ask: async (signal) => (page.value ? get<ArtifactPage>(inLevel(props.level, 'artifacts', page.value.id), {}, signal) : null),
  got: (answer) => { artifact.value = answer },
  every: () => 30_000,
  key: () => page.value?.id,
})
const changes = useChanges(() => props.level, askArtifact)
const { making } = changes

/** How often something ended that may have written in it: the files that show are asked for again. */
const fresh = ref(0)
const calls = useCalls({ level: props.level, module: 'storage', name: props.name }, () => {
  fresh.value += 1
  void now()
})
const form = shallowRef<Started | null>(null)
const would = ref<'reset' | 'update' | null>(null)
const keeps = computed(() => useLeft(props.level, ['projects', props.name, form.value?.operation ?? '']))
function started(id: string): void {
  const { value: of } = form
  if (!of) return
  calls.follow(id, of.operation, of.says, keeps.value.sent())
}
const approve = (seen: string[]) => void calls.begin('storage.approve_secrets', { scope: props.name, confirm: true, seen }, 'Approve secrets')
const open = () => void calls.begin('storage.open', { scope: props.name }, 'Open in VS Code')
const cachesOf = ({ removed }: Record<string, unknown>) => (Array.isArray(removed) ? removed.map(String) : [])
const partsOf = (report: Record<string, unknown>, which: 'added' | 'by_hand') => (Array.isArray(report[which]) ? report[which] as { part: string; file: string }[] : [])
const buttonsOf = ({ buttons }: Record<string, unknown>) => (Array.isArray(buttons) ? buttons.map(String) : [])
const told = (call: Call) => toldOf(call)
</script>

<template>
  <section class="page">
    <div class="crumbs"><RouterLink :to="pageIn(level, 'projects')">Projects</RouterLink><span>›</span><span class="mono">{{ visible(name) }}</span></div>
    <EmptyState v-if="gone" title="This project is not here">
      <span><SaidWords :text="gone.message" />. It may have been renamed, moved to the trash, or be of another level. <SaidWords :text="gone.hint ?? ''" /></span>
      <RouterLink class="button" :to="pageIn(level, 'projects')">See the projects</RouterLink>
    </EmptyState>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <template v-if="page && !gone">
      <div class="row">
        <div class="stack grow query-head">
          <div class="row">
            <h1 class="mono">{{ visible(page.scope) }}</h1>
            <span v-if="page.kind" class="pill is-quiet">{{ visible(page.kind) }}</span>
            <StagePill v-if="artifact?.artifact.stage" :stage="artifact.artifact.stage" />
            <span v-if="page.status !== 'open'" class="pill">{{ visible(page.status) }}</span>
            <span v-if="page.classification" class="pill is-quiet">{{ visible(page.classification) }}</span>
          </div>
          <p v-if="page.purpose" class="muted">{{ visible(page.purpose) }}</p>
        </div>
        <PinButton :level="level" :of="{ id: page.id, name: page.scope }" :visit="visit" />
        <KeyButton act="openInCode" look="main" :unavailable="calls.busy('storage.open')" @press="open">Open in VS Code</KeyButton>
      </div>
      <ActionsCard :project="page" :calls="calls" @form="form = $event" @would="would = $event" />
    </template>
    <CallsCard :calls="calls" :told="told" />
    <template v-if="page && !gone">
      <div class="project-side">
        <div class="stack">
          <StandingCard :level="level" :project="page" :warnings="warnings" />
          <ReadmeCard v-if="page.readme" :readme="page.readme" />
          <FilesCard :level="level" :scope="page.scope" :fresh="fresh" />
        </div>
        <aside class="stack">
          <SecretsCard :scope="page.scope" :secrets="page.secrets" :unavailable="notActive(level) ?? calls.busy('storage.approve_secrets')" @approve="approve" />
          <section class="card" aria-label="What it belongs to">
            <InitiativeField :id="page.id" :level="level" :fixed="notActive(level)" :making="making" :page="artifact" :changes="changes" />
            <LinksCard v-if="artifact" :level="level" :page="artifact" />
          </section>
        </aside>
      </div>
      <OperationBox
        v-if="form?.form" :level="level" :operation="form.operation" :title="`${form.label.replace('…', '')} · ${page.scope}`" :does="form.form.does" :filled="{ scope: page.scope }" :shown="form.form.shown" :keeps="keeps"
        @started="started" @cancel="form = null"
      >
        <p v-if="form.form.note" class="small">{{ form.form.note }}</p>
        <template v-if="form.operation === 'storage.debug'">
          <p class="small">It starts under debugpy<template v-if="page.port"> on <span class="mono">127.0.0.1:{{ page.port }}</span></template>, with the secrets that are approved, and waits until VS Code attaches: Run and Debug, “Attach to a debug run toft started”.</p>
          <p class="muted small">Any program of yours could attach while it waits. It listens on this machine only, and until the task ends or you cancel it.</p>
        </template>
      </OperationBox>
      <DryRunBox
        v-if="would === 'reset'" :calls="calls" operation="storage.project_reset" :params="{ scope: page.scope }" :title="`Reset ${page.scope}?`" keep="Keep it as it is" does="Reset" says="Reset" danger @done="would = null"
      >
        <p>Deletes its caches and makes its venv again from uv.lock. The venv it has goes only once the new one is whole: when that can’t be made, without a network say, the old one stays. Your files stay.</p>
        <template #would="{ report }">
          <ul v-if="cachesOf(report).length" class="project-would"><li v-for="cache in cachesOf(report)" :key="cache" class="mono">{{ visible(cache) }}</li></ul>
          <p v-else>There is nothing to delete: it only makes the venv.</p>
        </template>
      </DryRunBox>
      <DryRunBox
        v-if="would === 'update'" :calls="calls" operation="storage.project_update" :params="{ scope: page.scope }" :title="`Update ${page.scope} from the template`" keep="Leave it as it is" does="Update" says="Update from template"
        :nothing="(report) => (partsOf(report, 'added').length || buttonsOf(report).length ? null : partsOf(report, 'by_hand').length ? 'There is nothing that toft can add by itself.' : 'It has every part of the template.')" @done="would = null"
      >
        <p>Adds what the template has and this project lacks, and sets its name in toft’s buttons for VS Code. It changes no other line of yours.</p>
        <template #would="{ report }">
          <ul class="project-would"><li v-for="one in partsOf(report, 'added')" :key="one.part + one.file"><b>{{ visible(one.part) }}</b> <span class="mono">{{ visible(one.file) }}</span></li><li v-if="buttonsOf(report).length"><b>its name</b> in {{ buttonsOf(report).map(visible).join(', ') }}</li></ul>
        </template>
      </DryRunBox>
    </template>
    <p v-else-if="!gone && !failure" class="muted">Asking for the project…</p>
  </section>
</template>
