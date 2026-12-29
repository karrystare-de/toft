<script setup lang="ts">
// Screen 10: one document. Its text is written in an editor and kept as it is typed (`keeper.ts`);
// beside it are its kind, its tags, its versions and its links. Personal's is read-only in a
// tenant, and so is one in the trash. Of a design it is screen 18: its stages, its baseline, its
// sections and its review checklist stand around the text (`../designs/`).
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { useChanges } from '../../changes'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import type { Act } from '../../acts'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import SaidWords from '../../components/SaidWords.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import { isLong, type Outlined } from '../../editor/heads'
import { followLost } from '../../focus'
import { focusing, useText } from '../../focusmode'
import NeighboursGraph from '../../graph/NeighboursGraph.vue'
import { useKey } from '../../keys'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import { openIn } from '../artifacts/address'
import NameForm from '../artifacts/NameForm.vue'
import { type ArtifactPage, implementing } from '../artifacts/shapes'
import PinButton from '../artifacts/PinButton.vue'
import TagsRow from '../artifacts/TagsRow.vue'
import { useDesign } from '../designs/design'
import { ChecklistPanel, DesignBar, DesignSections, ProjectButton } from '../designs/load'
import UnsortedLine from '../inbox/UnsortedLine.vue'
import { InitiativeField } from '../initiatives/load'
import MadeFrom from '../use/MadeFrom.vue'
import UseHere from '../use/UseHere.vue'
import { useActs } from './acts'
import ApartBox from './ApartBox.vue'
import { backlinksOf } from './backlinks'
import BacklinksPanel from './BacklinksPanel.vue'
import { useBroken } from './broken'
import BrokenLinks from './BrokenLinks.vue'
import EditorBox from './EditorBox.vue'
import FocusButton from './FocusButton.vue'
import { useFollow } from './follow'
import { openedAt, wasMadeNow } from './fresh'
import KindRow from './KindRow.vue'
import LinksPanel from './LinksPanel.vue'
import MoreMenu from './MoreMenu.vue'
import { useDocument } from './open'
import OutlineBox from './OutlineBox.vue'
import SaveLine from './SaveLine.vue'
import SaveVersion from './SaveVersion.vue'
import SectionsBox from './SectionsBox.vue'
import TrashNote from './TrashNote.vue'
import UnkeptBox from './UnkeptBox.vue'
import { useUnlinked } from './unlinked'
import UnlinkedPanel from './UnlinkedPanel.vue'
import VersionsPanel from './VersionsPanel.vue'

const props = defineProps<{ level: string; id: string }>()
const name = computed(() => visible(labelOf(props.level)))

const first = wasMadeNow(props.id)
const heading = openedAt(props.id)
const { words, document, keeper, elsewhere, failure, now, title, gone, personal, trashed, fixed, letGo, isOnItsWay, findSoon, visit } =
  useDocument({ level: props.level, id: props.id, isMine: () => acts.isRewriting(), hasCarried: (edit) => acts.hasPut(edit) })
useKey(() => (isOnItsWay.value ? 'find' : undefined), findSoon, { does: () => 'Find in the text' })
useText(() => !!keeper.value || (!gone.value && !failure.value))
useTitle(() => document.value && title.value)

const acts = useActs({ level: () => props.level, document, keeper, now })
const { making } = acts
const artifact = shallowRef<ArtifactPage | null>(null)
const { failure: notLinked, now: nowLinked } = usePoll<ArtifactPage>({
  ask: (signal) => get(inLevel(props.level, 'artifacts', props.id), {}, signal),
  got: (answer) => { artifact.value = answer },
  every: () => 30_000,
  own: 'failure',
})
const design = useDesign(() => props.level, document, keeper)
const { isDesign, design: about } = design
/** The projects that implement a design; null until that is known. */
const projects = computed(() => (artifact.value ? implementing(artifact.value.links) : notLinked.value ? [] : null))
/** Its page in a level, by its id there. */
const pageOf = (level: string, id: string) => openIn(level, { id, type: 'document', kind: isDesign.value ? 'design' : null })
const changes = useChanges(() => props.level, async () => { await Promise.all([nowLinked(), now()]) })
const { change: changeArtifact, making: linking } = changes

const page = useTemplateRef('page')
const more = useTemplateRef('more')
const trashNote = useTemplateRef('trashNote')
const editorBox = useTemplateRef('editorBox')
// what had the focus goes as the document comes into the trash, or out of it
watch(trashed, async () => {
  if (!page.value?.querySelector('.menu-place, .trash-note')?.contains(window.document.activeElement)) return
  await nextTick()
  ;(trashNote.value ?? more.value)?.focus()
})

const addingSections = ref(false)
const renaming = ref(false)
function renamed(): void {
  renaming.value = false
  void nextTick(() => more.value?.focus())
}
async function copyLink(): Promise<void> {
  const address = window.location.origin + pageOf(props.level, props.id)
  if (await attempt(() => navigator.clipboard.writeText(address))) tell('Copied the link to it.')
}

const follow = useFollow({
  level: () => props.level, id: () => props.id,
  goTo: (heading) => { if (heading) editorBox.value?.goTo(heading); else tell('It is a link to this document itself.') },
})
const outlineBox = useTemplateRef('outlineBox')
const outlined = shallowRef<Outlined | null>(null)
/** Whether it was long as it opened: what is typed in it brings no other panel. */
const long = ref<boolean | null>(null)
watch(keeper, (now) => { if (now) long.value ??= isLong(now.text()) }, { immediate: true })

type Panel = 'checklist' | 'outline' | 'backlinks' | 'unlinked' | 'versions' | 'links' | 'graph'
const picked = shallowRef<Panel | null>(null)
useKept('panel', picked)
/** A design opens at its checklist, which nothing else has, and a long text at its outline. */
const panel = computed<Panel>(() => (picked.value && (isDesign.value || picked.value !== 'checklist') ? picked.value : isDesign.value ? 'checklist' : long.value ? 'outline' : 'backlinks'))
const unlinked = useUnlinked({ level: props.level, id: props.id, title: () => document.value?.title, isOpen: () => panel.value === 'unlinked', then: nowLinked })
const { count: unlinkedCount, failure: notLooked } = unlinked
const broken = useBroken({ level: props.level, id: props.id, keeper, document, box: editorBox, isOpen: () => panel.value === 'links', then: nowLinked })
const { count: brokenCount } = broken
const panels = computed<{ name: Panel; label: string; act: Act; count?: number | string }[]>(() => [
  ...(isDesign.value ? [{ name: 'checklist' as const, label: 'Checklist', act: 'checklist' as const, count: about.value ? `${about.value.ticked}/${about.value.lines}` : undefined }] : []),
  { name: 'outline', label: 'Outline', act: 'filter', count: outlined.value?.heads.length },
  { name: 'backlinks', label: 'Backlinks', act: 'backlinks', count: artifact.value ? backlinksOf(artifact.value.links).length : undefined },
  { name: 'unlinked', label: 'Unlinked', act: 'unlinkedPanel', count: unlinkedCount.value },
  { name: 'versions', label: 'Versions', act: 'versions', count: document.value?.versions },
  { name: 'links', label: 'Links', act: 'links', count: brokenCount.value },
  { name: 'graph', label: 'Graph', act: 'graphPanel' },
])
/** Alt+B goes to the backlinks, and from them to the unlinked ones; the links that show have their key for
 * one that is broken, and the outline for its field. */
const isKeyless = (name: Panel) => (name === 'unlinked' ? panel.value !== 'backlinks' : name === panel.value && ['links', 'backlinks', 'outline'].includes(name))
/** Restore, or the choice between two texts, is on the key that compares then. */
const comparesElsewhere = computed(() => trashed.value || !!keeper.value?.state.apart)
const segment = () => page.value?.querySelector<HTMLElement>('.document-panel .segment[aria-current]')
// what had the focus in one goes with it
followLost(panel, segment)
async function showPanel(name: Panel): Promise<void> {
  picked.value = name
  await nextTick()
  segment()?.focus()
}
/** The outline is there to go somewhere by: its field has the focus with it. */
async function pick(name: Panel): Promise<void> {
  picked.value = name
  if (name !== 'outline') return
  await nextTick()
  outlineBox.value?.focus()
}
const size = computed(() => {
  void keeper.value?.state.keptAt // it is counted again when it is kept
  void document.value
  const text = keeper.value?.text() ?? ''
  if (text.length > 1_000_000) return `${(text.length / 1_000_000).toFixed(1)} million letters`
  const count = text.match(/\S+/g)?.length ?? 0
  return `${count} word${count === 1 ? '' : 's'}`
})
</script>

<template>
  <section ref="page" class="page of-text">
    <div v-if="!focusing" class="crumbs">
      <RouterLink v-if="isDesign" :to="pageIn(level, 'designs')">Design library</RouterLink>
      <RouterLink v-else :to="pageIn(level, 'knowledge')">Knowledge base</RouterLink><span>›</span>
      <span v-if="isDesign">{{ visible(about?.template ?? '…') }}</span>
      <RouterLink v-else-if="document" :to="withQuery(pageIn(level, 'knowledge'), { kind: document.kind })">{{ visible(document.kind) }}</RouterLink>
      <span v-else class="mono">{{ visible(props.id) }}</span>
    </div>
    <EmptyState v-if="gone" title="This document is not here any more">
      <span>It was deleted for good, or it is of another level. <SaidWords :text="gone.hint ?? ''" /></span>
      <RouterLink class="button" :to="pageIn(level, 'knowledge')">See the documents of {{ name }}</RouterLink>
    </EmptyState>
    <ErrorBox v-else-if="failure && keeper?.state.phase !== 'failing'" :issue="failure" />
    <template v-if="document && !gone">
      <div v-if="personal" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ name }}.</b> Change it at the Personal level: every tenant then sees it as it is there. To go on from it here, take a copy: that one is {{ name }}’s own.</span>
        <RouterLink class="button" :to="pageOf('personal', document.id.replace(/^personal:/, ''))">Open in Personal</RouterLink>
        <UseHere :level="level" :of="{ ...document, type: 'document', name: document.title }" />
      </div>
      <TrashNote v-else-if="trashed" ref="trashNote" :title="title" :until="document.restore_by" :unavailable="notActive(level) ?? making" :level="level" :of="document.id" :restore="acts.restore" />
      <div class="row" data-del>
        <div class="row grow">
          <LevelDot :personal="personal || level === 'personal'" said />
          <NameForm v-if="renaming" :level="level" form="docs.rename" types-on :of="document.id" :called="`another title for “${visible(title)}”`" label="Its title" does="Rename" :begin="title" :save="acts.rename" @cancel="renamed" />
          <h1 v-else>{{ visible(title) }}</h1>
          <StatusPill v-if="document.status !== 'active'" :status="document.status" />
        </div>
        <div class="row document-acts">
          <SaveLine v-if="keeper" :keeper="keeper" :document="document" :read-only="!!fixed" :why="personal || trashed ? null : fixed" :elsewhere="elsewhere" />
          <SaveVersion :keeper="keeper" :fixed="fixed" @saved="now" />
          <FocusButton v-if="keeper" :text="() => editorBox" />
          <ProjectButton v-if="isDesign && !trashed && !focusing" :level="level" :acts="design" :projects="projects" :fixed="fixed" :change="changeArtifact" :making="linking" :keyless="!keeper || ['failing', 'apart'].includes(keeper.state.phase)" @links="showPanel('links')" />
          <PinButton v-if="!trashed && !focusing" :level="level" :of="{ id: document.id, name: title }" :visit="visit" />
          <MoreMenu v-if="!trashed && !focusing" ref="more" :level="level" :document="document" :fixed="fixed" :making="making" :todo="() => editorBox?.todo() ?? null" @rename="renaming = true" @sections="addingSections = true" @task="acts.makeTask" @print="editorBox?.print()" @copy="copyLink" @archive="acts.toggleArchive" @trash="acts.trash" />
        </div>
      </div>
      <template v-if="!focusing">
        <SectionsBox v-if="addingSections" :level="level" :title="title" :acts="acts" @close="addingSections = false" />
        <UnsortedLine v-if="artifact?.artifact.unsorted && !personal && !trashed" :level="level" :of="artifact.artifact" :fixed="fixed" :change="changeArtifact" />
        <MadeFrom :id="document.id" :level="level" />
        <div class="row about-document">
          <KindRow :document="document" :kinds="words.kinds" :without="isDesign ? 'stage' : undefined" :fixed="fixed" :making="making" @kind="acts.setKind" @fields="acts.setFields" />
          <TagsRow :id="document.id" :level="level" :tags="document.tags" :fixed="fixed" :changes="changes" />
          <InitiativeField v-if="isDesign" :id="document.id" :level="level" :page="artifact" :fixed="fixed" :making="linking" :changes="changes" />
          <span class="muted">Created <TimeOf :at="document.created_at" /> · {{ size }}</span>
        </div>
        <DesignBar v-if="isDesign" :level="level" :document="document" :acts="design" :fixed="fixed" :making="making" :projects="projects" :move-to="acts.moveTo" :keyless="comparesElsewhere || panel === 'versions'" @checklist="showPanel('checklist')" />
      </template>
    </template>
    <template v-if="keeper">
      <ApartBox v-if="keeper.state.apart" :keeper="keeper" :apart="keeper.state.apart" :to-text="() => editorBox?.focus()" />
      <UnkeptBox v-else-if="keeper.state.phase === 'failing'" :keeper="keeper" :title="title" :kind="document?.kind ?? 'note'" :besides="design.asNew()" @dropped="letGo" />
      <div v-if="!gone || keeper.state.phase !== 'kept'" class="document" :class="{ 'is-design': isDesign }">
        <DesignSections v-if="isDesign && document && !gone && !focusing" :level="level" :acts="design" :keeper="keeper" @go="editorBox?.goTo($event)" />
        <EditorBox ref="editorBox" :key="keeper.writer" :keeper="keeper" :title="title" :read-only="!!fixed || !!gone" :fixed="fixed" :first="first" :heading="heading" :document="document" :kept="document?.place" :back="acts.undoTask" @follow="follow" @task="acts.makeTask" @outlined="outlined = $event" />
        <aside v-if="document && !gone && !focusing" class="document-panel" :aria-label="`${isDesign ? 'Checklist, outline' : 'Outline'}, backlinks, unlinked mentions, versions, links and graph`">
          <div class="segments">
            <KeyButton v-for="one in panels" :key="one.name" v-bind="isKeyless(one.name) ? { alike: true as const } : { act: one.act }" look="segment" :current="panel === one.name" @press="pick(one.name)">{{ one.label }} <span v-if="one.count !== undefined" class="count">{{ one.count }}</span></KeyButton>
          </div>
          <ErrorBox v-if="panel === 'unlinked' ? notLooked : !['versions', 'checklist', 'outline'].includes(panel) && notLinked" :issue="(panel === 'unlinked' ? notLooked : notLinked)!" />
          <ChecklistPanel v-if="panel === 'checklist'" :acts="design" :fixed="fixed" />
          <OutlineBox v-else-if="panel === 'outline'" ref="outlineBox" :outlined="outlined" @go="editorBox?.goToHead($event)" />
          <BacklinksPanel v-else-if="panel === 'backlinks' && (artifact || !notLinked)" :id="document.id" :level="level" :links="artifact?.links ?? null" />
          <UnlinkedPanel v-else-if="panel === 'unlinked' && (unlinked.found.value || !notLooked)" :level="level" :unlinked="unlinked" />
          <VersionsPanel v-else-if="panel === 'versions'" :id="document.id" :level="level" :latest="Math.max(document.latest, keeper.state.latest)" :fixed="fixed" :bring-back="acts.restoreVersion" :baseline="isDesign ? design : undefined" :keyless="comparesElsewhere" />
          <LinksPanel v-else-if="panel === 'links'" :level="level" :page="artifact" :fixed="fixed" :changes="changes">
            <BrokenLinks :level="level" :broken="broken" :fixed="fixed" />
          </LinksPanel>
          <NeighboursGraph v-else-if="panel === 'graph'" :id="document.id" :level="level" :name="title" :links="artifact?.links ?? null" />
        </aside>
      </div>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the document… <FocusButton v-if="focusing" :text="() => null" /></p>
  </section>
</template>
