<script setup lang="ts">
// Screen 10: one document. Its text is written in an editor and kept as it is typed (`keeper.ts`);
// beside it are its kind, its tags, its versions and its links. Personal's is read-only in a
// tenant, and so is one in the trash.
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel, post } from '../../api'
import { useChanges } from '../../changes'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import StatusPill from '../../components/StatusPill.vue'
import { useKey } from '../../keys'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { useTitle } from '../../title'
import NameForm from '../artifacts/NameForm.vue'
import TagsRow from '../artifacts/TagsRow.vue'
import ApartBox from './ApartBox.vue'
import { useDocumentChanges } from './changes'
import EditorBox from './EditorBox.vue'
import { wasMadeNow } from './fresh'
import KindRow from './KindRow.vue'
import { findKeeper, type Keeper, keepText } from './keeper'
import LinksPanel from './LinksPanel.vue'
import SaveLine from './SaveLine.vue'
import { type Document, type Saved, titleOf } from './shapes'
import UnkeptBox from './UnkeptBox.vue'
import VersionsPanel from './VersionsPanel.vue'
import { useDocumentWords } from './words'

const props = defineProps<{ level: string; id: string }>()
const name = computed(() => visible(labelOf(props.level)))
const words = useDocumentWords(props.level)

/** What it is now, but for its text: that is the keeper's. */
const about = shallowRef<Document | null>(null)
/** A text the page was left with, and that is not kept yet, is there before any answer. */
const keeper = shallowRef<Keeper | null>(findKeeper(props.level, props.id) ?? null)
const first = wasMadeNow(props.id)
const elsewhere = ref(false) // the text that shows was written somewhere else
let ours = false // a change made here gives it another text
const { failure, now } = usePoll<Document>({
  ask: (signal) => get(inLevel(props.level, 'documents', props.id), { unless_edit: keeper.value?.edit() }, signal),
  got(answer) {
    about.value = { ...answer, text: null }
    if (!keeper.value || keeper.value.ended()) keeper.value = keepText({ level: props.level, document: answer, versionAfter: () => words.value.settings.version_after_s })
    if (!keeper.value.seen(answer) || ours) return
    elsewhere.value = true
    tell(`“${answer.title}” was changed elsewhere: this is its text now.`, { hint: 'Its versions show what changed.' })
  },
  every: () => 5000,
  own: 'failure',
})
onBeforeUnmount(() => keeper.value?.leave())
watch(() => keeper.value?.state.keptAt, () => { elsewhere.value = false })

const document = computed(() => about.value)
const title = computed(() => (document.value ? titleOf(document.value) : ''))
useTitle(() => document.value && title.value)
/** It is not in the level (any more). What was typed here is still shown, when there is any. */
const gone = computed(() => (failure.value?.code === 'DOCUMENT_NOT_FOUND' ? failure.value : null))
const personal = computed(() => props.level !== 'personal' && document.value?.level === 'personal')
const trashed = computed(() => document.value?.status === 'trashed')
/** Why nothing of it can be changed here. */
const fixed = computed(() => {
  if (personal.value) return `Personal’s is read-only in ${name.value}: open it in Personal`
  if (trashed.value) return 'It is in the trash: restore it first'
  return notActive(props.level) ?? (document.value?.read_only ? `${name.value} takes no changes now` : null)
})

// first among the recent ones; a level that can't be changed keeps none, which is no failure
watch(() => document.value?.id, (id) => {
  if (id) post(inLevel(props.level, 'artifacts', id, 'visit')).catch(() => undefined)
}, { immediate: true })

const { change, making } = useDocumentChanges(() => props.level, now)
const changes = ref(0)
const { change: changeArtifact } = useChanges(() => props.level, async () => { changes.value += 1; await now() })
/** Have what was typed kept before a change that is about the text. */
const flushed = async () => { await keeper.value?.flush() }
/** Make a change that gives the document another text: it is shown without a word. */
async function rewriting(make: () => Promise<boolean>): Promise<boolean> {
  ours = true
  try {
    return await make()
  } finally {
    ours = false
  }
}
const id = computed(() => document.value?.id ?? props.id)

const more = ref(false)
const moreButton = useTemplateRef('moreButton')
const menu = useTemplateRef('menu')
watch(more, async (open) => {
  await nextTick()
  if (open) menu.value?.querySelector<HTMLElement>('button, a')?.focus()
  else moreButton.value?.focus()
})
useKey(() => (more.value ? 'Escape' : undefined), () => { more.value = false })
const from = (run: () => unknown) => { more.value = false; void run() }

const naming = ref<'version' | 'title' | 'restored' | null>(null)
const saveButton = useTemplateRef('saveButton')
watch(naming, (now, was) => { if (!now) void nextTick(() => (was === 'version' ? saveButton : moreButton).value?.focus()) })
async function saveVersion(called: string): Promise<void> {
  if (naming.value !== 'version') return // the second of a double click
  naming.value = null
  let saved: Saved | undefined
  if (!await attempt(async () => { saved = await keeper.value?.keepVersion(called || undefined) }) || !saved) return
  const { version, name: its } = saved
  if (saved.new) tell(`Kept version ${version}${its ? ` “${its}”` : ''} (docs.save).`, { hint: 'Every version stays: Versions compares them, and brings one back.' })
  else tell(called ? `Version ${version} is called “${its}” now (docs.save).` : `Nothing changed since version ${version}.`)
  await now()
}
async function rename(to: string): Promise<void> {
  const was = title.value
  if (to === was || await change(id.value, ['rename', { to }], () => ({ text: `“${was}” is called “${to}” now (docs.rename).`, back: ['rename', { to: was }] }))) naming.value = null
}
const setKind = (kind: string) => rewriting(() => change<{ was: string }>(
  id.value, ['kind', { kind }], ({ was }) => ({ text: `“${title.value}” is ${/^[aeiou]/.test(kind) ? 'an' : 'a'} ${kind} now (docs.set_kind).`, back: ['kind', { kind: was }] }), flushed,
))
function setFields(fields: Record<string, string>) {
  const was = Object.fromEntries(Object.keys(fields).map((field) => [field, document.value?.fields[field] ?? '']))
  const said = Object.entries(fields).map(([field, value]) => `${field} ${value}`).join(', ')
  return change(id.value, ['fields', { fields }], () => ({ text: `“${title.value}”: ${said} (docs.set_fields).`, back: ['fields', { fields: was }] }))
}
const archived = computed(() => document.value?.status === 'archived')
const toggleArchive = () => (archived.value
  ? change(id.value, ['unarchive'], () => ({ text: `“${title.value}” is in lists again (docs.unarchive).`, back: ['archive'] }))
  : change(id.value, ['archive'], () => ({ text: `Archived “${title.value}”: it leaves the lists, and keeps its links (docs.archive).`, back: ['unarchive'] })))
const trash = () => change(id.value, ['delete'], () => ({ text: `Moved “${title.value}” to the trash: it can be restored for 30 days (docs.delete).`, back: ['restore'] }), flushed)
async function restore(as_?: string): Promise<void> {
  const done = await change(id.value, ['restore', as_ ? { as_ } : {}], () => ({ text: `“${as_ ?? title.value}” is back (docs.restore).`, back: ['delete'] }))
  if (!done) return
  naming.value = null
  keeper.value?.again().catch(() => {}) // what was typed before it went
}
const restoreVersion = (version: number) => rewriting(() => change<Saved>(
  id.value, ['save', { from_version: version }],
  (saved) => (saved.new
    ? { text: `The document has the text of version ${version} again, as version ${saved.version} (docs.save).`, back: ['save', { from_version: saved.version - 1 }] }
    : { text: `The document has the text of version ${version} already.`, same: true }),
  flushed,
))
async function copyLink(): Promise<void> {
  const address = window.location.origin + pageIn(props.level, 'documents', id.value)
  if (await attempt(() => navigator.clipboard.writeText(address))) tell('Copied the link to it.')
}

/** Let what was typed go: the page starts again from what the document holds. */
async function letGo(): Promise<void> {
  keeper.value?.drop()
  keeper.value = null
  await now()
}
const panel = ref<'versions' | 'links'>('versions')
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
  <section class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'knowledge')">Knowledge base</RouterLink><span>›</span>
      <RouterLink v-if="document" :to="withQuery(pageIn(level, 'knowledge'), { kind: document.kind })">{{ visible(document.kind) }}</RouterLink>
      <span v-else class="mono">{{ visible(props.id) }}</span>
    </div>
    <EmptyState v-if="gone" title="This document is not here any more">
      <span>It was deleted for good, or it is of another level. {{ visible(gone.hint ?? '') }}</span>
      <RouterLink class="button" :to="pageIn(level, 'knowledge')">See the documents of {{ name }}</RouterLink>
    </EmptyState>
    <ErrorBox v-else-if="failure && keeper?.state.phase !== 'failing'" :issue="failure" />
    <template v-if="document && !gone">
      <div v-if="personal" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ name }}.</b> Change it at the Personal level: every tenant then sees it as it is there.</span>
        <RouterLink class="button" :to="pageIn('personal', 'documents', document.id.replace(/^personal:/, ''))">Open in Personal</RouterLink>
      </div>
      <div v-else-if="trashed" class="warnings row">
        <span class="grow"><b>In the trash.</b> It can be restored until {{ wholeMoment(document.restore_by) }}, with its text and every version.</span>
        <NameForm v-if="naming === 'restored'" label="Another title for it" act="Restore" :begin="title" @save="restore" @cancel="naming = null" />
        <template v-else>
          <KeyButton keys="Alt+W" look="main" :unavailable="notActive(level) ?? making" @press="restore()">Restore</KeyButton>
          <KeyButton keys="Alt+X" :unavailable="notActive(level) ?? making" @press="naming = 'restored'">Restore under another title…</KeyButton>
        </template>
      </div>
      <div class="row">
        <div class="row grow">
          <LevelDot :personal="personal || level === 'personal'" :read-only="personal" />
          <NameForm v-if="naming === 'title'" label="Its title" act="Rename" :begin="title" @save="rename" @cancel="naming = null" />
          <h1 v-else>{{ visible(title) }}</h1>
          <StatusPill v-if="document.status !== 'active'" :status="document.status" />
        </div>
        <div class="row document-acts">
          <SaveLine v-if="keeper" :keeper="keeper" :document="document" :read-only="!!fixed" :elsewhere="elsewhere" />
          <NameForm v-if="naming === 'version'" label="Name this version, or leave it empty" act="Save" optional @save="saveVersion" @cancel="naming = null" />
          <KeyButton v-else ref="saveButton" keys="Ctrl+S" :unavailable="fixed" @press="naming = 'version'">Save version</KeyButton>
          <div v-if="!trashed" class="menu-place">
            <KeyButton ref="moreButton" keys="Alt+M" :aria-expanded="more" @press="more = !more">More</KeyButton>
            <div v-if="more" ref="menu" class="menu" role="group" aria-label="More actions">
              <KeyButton keys="Alt+R" :unavailable="fixed" @press="from(() => { naming = 'title' })">Rename…</KeyButton>
              <KeyButton keys="Alt+C" @press="from(copyLink)">Copy link</KeyButton>
              <RouterLink :to="pageIn(level, 'artifacts', document.id)">What touched it, its description</RouterLink>
              <hr>
              <KeyButton keys="E" :unavailable="fixed ?? making" @press="from(toggleArchive)">{{ archived ? 'Unarchive' : 'Archive' }}</KeyButton>
              <KeyButton keys="Alt+X" look="danger" :unavailable="fixed ?? making" @press="from(trash)">Move to trash</KeyButton>
            </div>
          </div>
        </div>
      </div>
      <div class="row about-document">
        <KindRow :document="document" :kinds="words.kinds" :fixed="fixed" :making="making" @kind="setKind" @fields="setFields" />
        <TagsRow :id="document.id" :level="level" :tags="document.tags" :fixed="fixed" :change="changeArtifact" />
        <span class="muted">Created {{ wholeMoment(document.created_at).slice(0, 10) }} · {{ size }}</span>
      </div>
    </template>
    <template v-if="keeper">
      <ApartBox v-if="keeper.state.apart" :keeper="keeper" :apart="keeper.state.apart" />
      <UnkeptBox v-else-if="keeper.state.phase === 'failing'" :keeper="keeper" :title="title" :kind="document?.kind ?? 'note'" @dropped="letGo" />
      <div v-if="(document && !gone) || keeper.state.phase !== 'kept'" class="document">
        <EditorBox :key="keeper.writer" :keeper="keeper" :title="title" :read-only="!!fixed || !!gone" :first="first" />
        <aside v-if="document && !gone" class="document-panel" aria-label="Versions and links">
          <div class="segments">
            <KeyButton keys="Alt+I" look="segment" :current="panel === 'versions'" @press="panel = 'versions'">Versions <span class="count">{{ document.versions }}</span></KeyButton>
            <KeyButton keys="Alt+L" look="segment" :current="panel === 'links'" @press="panel = 'links'">Links</KeyButton>
          </div>
          <VersionsPanel v-if="panel === 'versions'" :id="document.id" :level="level" :latest="Math.max(document.latest, keeper.state.latest)" :fixed="fixed" :bring-back="restoreVersion" />
          <LinksPanel v-else :id="document.id" :level="level" :fixed="fixed" :change="changeArtifact" :changes="changes" />
        </aside>
      </div>
    </template>
    <p v-else-if="!failure" class="muted">Asking for the document…</p>
  </section>
</template>
