<script setup lang="ts">
// One file of the library: what is in it, where it came from, which documents show it, and what
// can be done with it. Personal's is read-only in a tenant, and so is one in the trash.
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { beSure, get, inLevel } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import SaidWords from '../../components/SaidWords.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimedWords from '../../components/TimedWords.vue'
import TimeOf from '../../components/TimeOf.vue'
import { copyText } from '../../copy'
import { followLost } from '../../focus'
import { labelOf, notActive, pageIn, withQuery } from '../../levels'
import { asItIs } from '../../looking'
import { attempt, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import LinksCard from '../artifacts/LinksCard.vue'
import type { ArtifactPage } from '../artifacts/shapes'
import PinButton from '../artifacts/PinButton.vue'
import { useVisit } from '../artifacts/visit'
import { useWords } from '../artifacts/words'
import UnsortedLine from '../inbox/UnsortedLine.vue'
import { showing, useActs } from './acts'
import AddPlace from './AddPlace.vue'
import CopyingCard from './CopyingCard.vue'
import { queueOf } from './copying'
import DetailsCard from './DetailsCard.vue'
import FileMenu from './FileMenu.vue'
import { GROUPS, groupOf } from './kinds'
import MendForm from './MendForm.vue'
import MissingCard from './MissingCard.vue'
import PreviewCard from './PreviewCard.vue'
import RenameFile from './RenameFile.vue'
import { bareOf, counted, inPlaceOf, type LibraryFile } from './shapes'
import TypeSign from './TypeSign.vue'
import UsesCard from './UsesCard.vue'

const props = defineProps<{ level: string; id: string }>()
const router = useRouter()
const name = computed(() => visible(labelOf(props.level)))
const theirs = computed(() => props.level !== 'personal' && props.id.startsWith('personal:'))

const file = shallowRef<LibraryFile | null>(null)
useKept('library file', file)
const { failure, now: askFile } = usePoll<LibraryFile>({
  ask: (signal) => get(inLevel(props.level, 'library', props.id), {}, signal),
  got: (answer) => { file.value = answer },
  every: () => 10_000,
  own: 'failure',
})
const artifact = shallowRef<ArtifactPage | null>(null)
useKept('its artifact', artifact)
const { now: askArtifact } = usePoll<ArtifactPage>({
  ask: (signal) => get(inLevel(props.level, 'artifacts', props.id), {}, signal),
  got: (answer) => { artifact.value = answer },
  every: () => 30_000,
  own: 'failure', // the file's own says it already
})
const now = () => Promise.all([askFile(), askArtifact()])
const gone = computed(() => (failure.value && failure.value.code === 'LIBRARY_FILE_NOT_FOUND' ? failure.value : null))
const title = computed(() => bareOf(file.value?.title ?? ''))
useTitle(() => file.value && title.value)
const visit = useVisit(props.level, () => file.value?.id)

const trashed = computed(() => file.value?.status === 'trashed')
/** Why nothing of it can be changed here. */
const fixed = computed(() =>
  (theirs.value ? `Personal’s is read-only in ${name.value}: open it in Personal` : notActive(props.level) ?? (trashed.value ? 'It is in the trash: restore it first' : null)))
const acts = useActs({ level: () => props.level, file: () => file.value, now })
const { making, taken } = acts

const head = useTemplateRef('head')
const [renameButton, more, restoreButton] = [useTemplateRef('renameButton'), useTemplateRef('more'), useTemplateRef('restoreButton')]
const renaming = ref(false)
function start(): void {
  acts.forgive()
  renaming.value = true
}
async function renamed(): Promise<void> {
  renaming.value = false
  acts.forgive()
  await nextTick()
  renameButton.value?.focus()
}
const rename = async (to: string, takeOver?: boolean) => { if (await acts.rename(to, takeOver)) await renamed() }
/** Whether its own title is taken by now, or documents show another file by it: it comes back under
 * another. */
const naming = computed(() => trashed.value && (taken.value?.anyway || taken.value?.failure.code === 'LIBRARY_FILE_EXISTS'))
const wasNaming = ref(false)
watch(naming, (is) => { if (is) wasNaming.value = true })
watch(trashed, () => { wasNaming.value = false; renaming.value = false })
// what had the focus goes as the file comes into the trash, or out of it
followLost(trashed, () => restoreButton.value ?? more.value ?? head.value)
async function keepAway(): Promise<void> {
  wasNaming.value = false
  acts.forgive()
  await nextTick()
  restoreButton.value?.focus()
}

const said = (what: string, text: string) => async () => { if (await attempt(() => copyText(text, what))) tell(`Copied ${visible(text)}`) }
const copyEmbed = () => said('it', file.value?.embed ?? '')()
const copyLink = async () => {
  if (await attempt(() => copyText(window.location.origin + pageIn(props.level, 'library', props.id), 'the link'))) tell('Copied the link to it.')
}
/** Have the browser keep a copy: an address that is a download leaves the page where it is. */
const download = () => attempt(async () => {
  await beSure()
  const link = document.createElement('a')
  link.href = `${inLevel(props.level, 'library', props.id, 'file')}?save=1`
  link.download = file.value?.name ?? ''
  link.click()
})

const words = useWords(props.level)
const linking = ref(false)
const linkButton = useTemplateRef('linkButton')
watch(linking, (open) => { if (!open) void nextTick(() => linkButton.value?.focus()) })
/** The documents that name it have a card of their own. */
const links = computed(() => (artifact.value?.links ?? []).filter(({ type, direction }) => !(type === 'mentions' && direction === '<-')))

const place = useTemplateRef('place')
const mending = ref(false)
const queue = queueOf(props.level)
function mended(given: boolean): void {
  mending.value = false
  if (given) void now().then(() => nextTick(() => head.value?.focus({ preventScroll: true })))
}
async function apart(one: File | string): Promise<void> {
  mending.value = false
  await nextTick()
  place.value?.open(one)
}

const wide = shallowRef(false)
useKept('wide', wide, true)
const picture = ref('')
const group = computed(() => groupOf(file.value?.name ?? null, file.value?.kind))
const shows = computed(() => showing(file.value?.uses ?? []).length)
const newer = computed(() => artifact.value?.superseded_by ?? null)
</script>

<template>
  <section class="page library">
    <div class="crumbs">
      <RouterLink :to="pageIn(level, 'library')">Library</RouterLink><span>›</span>
      <RouterLink v-if="file" :to="withQuery(pageIn(level, 'library'), { type: group })">{{ GROUPS[group] }}</RouterLink>
      <span v-else class="mono">{{ visible(id) }}</span>
    </div>
    <EmptyState v-if="gone" title="This file is not in the library any more">
      <span>It was deleted for good, or it is of another level. <SaidWords :text="gone.hint ?? ''" /></span>
      <RouterLink class="button" :to="pageIn(level, 'library')">See the library of {{ name }}</RouterLink>
    </EmptyState>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <template v-if="file && !gone">
      <AddPlace ref="place" :level="level" @begun="router.push(asItIs(pageIn(level, 'library')))" />
      <CopyingCard :queue="queue" />
      <div v-if="theirs" class="personal-note">
        <span class="grow"><b>Personal · read-only in {{ name }}.</b> Documents here can show it<template v-if="file.embed"> with <code>{{ visible(file.embed) }}</code></template>; its title, source and tags are changed in Personal.</span>
        <RouterLink class="button" :to="pageIn('personal', 'library', bareOf(file.id))">Open in Personal</RouterLink>
      </div>
      <div v-if="trashed" class="warnings stack trash-note">
        <div class="row">
          <span class="grow"><b>In the trash.</b> It is kept until <TimeOf :at="file.restore_by" />, and then goes for good.</span>
          <KeyButton v-if="!wasNaming && !theirs" ref="restoreButton" act="restore" look="main" :unavailable="notActive(level) ?? making" @press="acts.restore()">Restore</KeyButton>
        </div>
        <RenameFile v-if="wasNaming" :begin="title" does="Restore as this" :making="making" :taken="taken" @save="acts.restore" @anyway="acts.restore($event, true)" @typed="acts.forgive" @cancel="keepAway" />
        <ErrorBox v-else-if="taken" :issue="taken.failure" />
      </div>
      <p v-else-if="file.status === 'superseded'" class="warnings">
        A newer one took its place<template v-if="newer">: <RouterLink :to="pageIn(level, 'library', newer.id)">{{ visible(bareOf(newer.name ?? newer.id)) }}</RouterLink></template>. Documents that name this one still show this one.
      </p>
      <p v-else-if="file.status === 'archived'" class="warnings"><b>Archived.</b> It is out of the list; the documents that name it still show it.</p>
      <UnsortedLine v-if="artifact?.artifact.unsorted && !theirs && !trashed" :level="level" :of="artifact.artifact" :fixed="fixed" :change="acts.artifact.change" />
      <div class="row top" data-del>
        <div class="stack of-file grow">
          <div class="row">
            <TypeSign :name="file.name" :kind="file.kind" :type="file.type" />
            <h1 ref="head" tabindex="-1">{{ visible(title) }}</h1>
            <StatusPill v-if="file.status !== 'active'" :status="file.status" />
          </div>
          <div class="row tight muted">
            <LevelDot :personal="theirs || level === 'personal'" said />
            <span>{{ theirs ? 'Personal' : name }} · {{ visible(file.type) }} · {{ file.size }}<template v-if="picture"> · {{ picture }}</template></span>
          </div>
        </div>
        <div class="row">
          <KeyButton act="copyText" :look="trashed ? 'plain' : 'main'" :unavailable="file.embed ? null : 'Another file has its title now: rename one of them first'" @press="copyEmbed">Copy ![[…]]</KeyButton>
          <KeyButton act="saveCopy" :unavailable="file.missing ? 'Its file is missing: give it again first' : trashed ? 'It is in the trash: restore it first' : null" @press="download">Download</KeyButton>
          <template v-if="!trashed">
            <KeyButton ref="renameButton" act="rename" :unavailable="fixed ?? (renaming ? 'Its title is below' : null)" @press="start">Rename</KeyButton>
            <PinButton :level="level" :of="{ id: file.id, name: title }" :visit="visit" />
            <FileMenu ref="more" :level="level" :file="file" :fixed="fixed" :making="making" @link="copyLink" @archive="acts.toggleArchive" @trash="acts.trash" />
          </template>
        </div>
      </div>
      <div v-if="renaming" class="card">
        <RenameFile :begin="title" does="Rename" :making="making" :taken="taken" @save="rename" @anyway="rename($event, true)" @typed="acts.forgive" @cancel="renamed">
          <span class="muted small">Documents that name it by its title follow. The file keeps its own name, <span class="mono">{{ visible(file.name) }}</span>.</span>
          <span v-if="level === 'personal'" class="small waits">Documents of tenants keep its old title, as Personal reads no tenant. They go on showing it by that one.</span>
        </RenameFile>
      </div>
      <p v-if="file.changed" class="warnings"><b>It is not as it was added.</b> Something outside toft changed it: compare it with where it came from, and add the one that is right as a file of its own.</p>
      <div class="file-page" :class="{ wide }">
        <div class="stack">
          <MissingCard v-if="file.missing && !trashed" :level="level" :file="file" :fixed="fixed" @mend="mending = true" />
          <PreviewCard v-else-if="!trashed" v-model:wide="wide" :level="level" :file="file" @download="download" @picture="picture = $event" />
          <section v-if="(file.missing || trashed) && shows" class="card" aria-label="In its place">
            <span>{{ shows === 1 ? 'The document that shows it has this in its place:' : `The ${counted(shows, 'document')} that show it have this in its place:` }}</span>
            <div class="in-place">
              <TypeSign :name="file.name" :kind="file.kind" />
              <span><TimedWords :text="inPlaceOf(file)" /> <span class="as-link">Open it</span></span>
            </div>
          </section>
          <UsesCard :level="level" :file="file" :links="artifact?.links ?? []" :keyless="file.kind === 'text' && !file.missing && !trashed" />
          <div v-if="artifact" class="stack">
            <div v-if="!linking" class="row ends"><KeyButton ref="linkButton" act="addLink" small :unavailable="fixed" @press="linking = true">Add a link</KeyButton></div>
            <LinksCard v-model:adding="linking" :level="level" :artifact="artifact.artifact" :links="links" :types="words.links" :fixed="fixed" :changes="acts.artifact" />
          </div>
        </div>
        <div class="stack">
          <DetailsCard :level="level" :file="file" :fixed="fixed" :picture="picture || null" :changes="acts.artifact" :keep="acts.setSource" />
          <section v-if="!trashed && file.embed" class="card" aria-label="In a document">
            <h2>In a document</h2>
            <code class="embed">{{ visible(file.embed) }}</code>
            <span class="muted">shows the file there. Without the <code>!</code> it is only a link to this page.</span>
          </section>
        </div>
      </div>
      <MendForm v-if="mending" :level="level" :file="file" @done="mended" @apart="apart" />
    </template>
    <p v-else-if="!failure" class="muted">Asking for the file…</p>
  </section>
</template>
