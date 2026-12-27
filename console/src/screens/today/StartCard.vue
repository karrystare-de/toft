<script setup lang="ts">
// "Start here", on Today of a tenant that is not set up yet: a profile, a lake, what it brings from Personal
// and a first backup. Each is ticked by what is there, and never by a press. Each is made in the form that its
// own screen has, over this page.
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { useOneAtATime } from '../../changes'
import { copyText } from '../../copy'
import { giveBack } from '../../focus'
import { labelOf, pageIn, start as console_ } from '../../levels'
import { asItIs, type Place } from '../../looking'
import { attempt, changed, tell } from '../../notices'
import { visible } from '../../text'
import { inPage } from '../../undos'
import CallBox from '../search/CallBox.vue'
import BackupPlan from '../storage/BackupPlan.vue'
import { goingOn, telling } from '../storage/backups'
import { touch } from '../storage/scopes'
import { AddProfile } from '../vault/load'
import BringBox from './BringBox.vue'
import PartCard from './PartCard.vue'
import type { StartLine } from './shapes'
import { putAway, sentence, thereOf, useStart } from './start'

const props = defineProps<{ level: string }>()
const { level } = props // the page is made anew for each
/** Something was made here, or taken back, that other cards tell of too. */
const emit = defineEmits<{ made: [] }>()
const name = computed(() => visible(labelOf(level)))
const part = useStart(level)
/** While something is missing. What nobody can tell brings no card: the cards of the day say that already, and
 * doctor does. Nor does it stand in a tenant whose folder is gone, where nothing can be made. */
const shows = computed(() => !!part.is?.shows && !part.is.put_away && part.failure?.code !== 'LEVEL_MISSING')

const OF: Record<StartLine['line'], { title: string; about: string }> = {
  profile: { title: 'A profile', about: 'How toft logs in to a source, such as a database. Its password goes to the keyring of this computer.' },
  lake: { title: 'A lake', about: 'Where pipelines and notebooks write their tables.' },
  personal: { title: 'What you bring from Personal', about: `Your own queries, pipelines, presets and templates. ${name.value} gets copies of its own.` },
  backup: { title: 'The first backup', about: 'Its catalogs, its files and its logins. Only the logins are encrypted, with a passphrase you choose: whoever can read the folder can read the rest.' },
}
const SIGN = { there: 'done', missing: 'not yet', not_known: 'not known' }
/** The screens that have what comes from Personal, by its type. */
const SCREENS: Record<string, string> = { query: 'Queries', pipeline: 'Pipelines', preset: 'Presets', template: 'Templates', document: 'Documents' }
/** The screen that has what is there, with all of it, whatever was filtered there. */
function screenOf({ line, type }: StartLine): { called: string; at: Place } {
  if (line === 'profile') return { called: 'the Vault', at: asItIs(pageIn(level, 'vault')) }
  if (line === 'lake') return { called: 'Lakes', at: asItIs(pageIn(level, 'lakes')) }
  if (line === 'backup') return { called: 'Backups', at: asItIs(pageIn(level, 'storage', 'backups')) }
  const called = SCREENS[type ?? ''] ?? 'Artifacts'
  return { called, at: asItIs(pageIn(level, called.toLowerCase())) }
}

/** A command without its first word, which is how toft is started here. */
const typed = ({ command }: StartLine) => command.replace(/^toft /, '')
async function copy(line: StartLine): Promise<void> {
  if (await attempt(() => copyText(`${console_.value?.toft ?? 'toft'} ${typed(line)}`, 'the command'))) tell('Copied the command.')
}

// -- its forms --------------------------------------------------------------------------------------

const box = ref<StartLine['line'] | null>(null)
const ready = ref(false) // whether what a backup would hold can be read
const opened = ref(0) // a form that never came, as its question was refused, is asked for again
function open(line: StartLine['line']): void {
  opened.value += 1
  ready.value = false
  box.value = line
}
/** Show what is there now: only that ticks a line. */
async function made(): Promise<void> {
  emit('made')
  await part.now()
}
async function kept(): Promise<void> {
  box.value = null
  await made()
}
const called = () => { // of a call, wherever its reader is once it ended
  touch()
  return made()
}
const backingUp = computed(() => goingOn(level, name.value))

// -- once it has no use any more ----------------------------------------------------------------------

const lacked = ref(false) // this page showed it, with something missing, and nobody put it away
watch(() => part.is, (now) => { if (now?.shows || now?.put_away) lacked.value = !now.put_away }, { immediate: true, flush: 'sync' })
const done = computed(() => lacked.value && !!part.is && part.is.there === part.is.total)
/** The one that is there and not ready: a profile without its host, say. */
const needs = computed(() => part.is?.lines.find(({ lacks }) => lacks))
watch(shows, (now) => {
  if (!now) giveBack(null) // the page has the focus that a button of it had
})
const { alone, making: dismissing } = useOneAtATime()
const dismiss = () => alone(async () => {
  if (!await attempt(() => putAway(level, true))) return
  const back = () => putAway(level, false).finally(part.now)
  changed('Start here is put away.', inPage(level, back), { hint: `The page of ${name.value} under Tenants shows it again.` })
  await part.now()
})
</script>

<template>
  <PartCard v-if="shows" class="start-card" :part="part" title="Start here" rows="start" says>
    <template v-if="part.is" #head><KeyButton act="dismiss" :unavailable="dismissing" @press="dismiss">Dismiss</KeyButton></template>
    <template v-if="part.is">
      <p class="muted">What makes {{ name }} ready for work. {{ part.is.there ? `${part.is.there} of ${part.is.total} done` : 'In any order. Each is ticked when it is there.' }}</p>
      <div v-for="one in part.is.lines" :key="one.line" class="start-line" :class="{ 'is-done': one.state === 'there' }" :data-row="one.line">
        <span class="start-sign" role="img" :aria-label="SIGN[one.state]"><template v-if="one.state === 'not_known'">?</template></span>
        <template v-if="one.state === 'there'">
          <div class="start-text"><b>{{ OF[one.line].title }}</b> <span class="mono small"><template v-if="one.at"><TimeOf :at="one.at" />, {{ one.size }}<template v-if="one.note">, {{ visible(one.note) }}</template></template><template v-else>{{ visible(thereOf(one)) }}</template></span></div>
          <RouterLink class="button small" :to="screenOf(one).at">Open {{ screenOf(one).called }}</RouterLink>
        </template>
        <template v-else>
          <div class="start-text">
            <b>{{ OF[one.line].title }}</b>
            <span class="muted">{{ OF[one.line].about }}</span>
            <span v-if="one.why" class="start-why">Not known: <SaidWords :text="one.why" /></span>
            <span v-else-if="one.note" class="start-why"><SaidWords :text="sentence(one.note)" /><template v-if="one.scope">{{ ' ' }}<RouterLink :to="pageIn(level, 'storage', 'scopes', one.scope)">See it in Storage</RouterLink></template></span>
            <span class="start-command"><span><TypedCommand :command="typed(one)" /></span><KeyButton alike small @press="copy(one)">Copy<span class="hidden"> the command of {{ OF[one.line].title.toLowerCase() }}</span></KeyButton></span>
          </div>
          <KeyButton v-if="one.line === 'profile'" act="newProfile" @press="open('profile')">Add a profile…</KeyButton>
          <KeyButton v-else-if="one.line === 'lake'" act="newLake" @press="open('lake')">Make a lake…</KeyButton>
          <KeyButton v-else-if="one.line === 'personal'" act="fromPersonal" @press="open('personal')">Pick from Personal…</KeyButton>
          <KeyButton v-else alike :unavailable="backingUp" @press="open('backup')">Back up now…</KeyButton>
        </template>
      </div>
    </template>
  </PartCard>
  <p v-if="done" class="muted" role="status">
    <template v-if="needs">That was the last of the four. Still to do: {{ visible(needs.lacks ?? '') }}. <RouterLink :to="screenOf(needs).at">Open {{ screenOf(needs).called }}</RouterLink></template>
    <template v-else>That was the last of the four: {{ name }} is ready for work.</template>
  </p>
  <AddProfile v-if="box === 'profile'" :key="opened" :level="level" @cancel="box = null" @kept="kept" />
  <CallBox
    v-if="box === 'lake'" :level="level" operation="storage.create" :title="`Make a lake in ${name}`" does="Make it" :filled="{ kind: 'lake' }" fixed stays :then="called"
    :said="({ name: lake }) => `Made the lake ${visible(String(lake))} (storage.create).`" @done="box = null"
  />
  <BringBox v-if="box === 'personal'" :level="level" @made="made" @close="box = null" />
  <CallBox
    v-if="box === 'backup'" :level="level" operation="backup.create" :title="`Back up ${name} now`" does="Back up now" :filled="{}" fixed :waits="!ready" :then="called"
    :said="(report) => `Backed up ${name} as ${visible(String(report.name ?? ''))} (backup.create).`" :see="telling(level, 'backup.create')" @done="box = null"
  >
    <BackupPlan :level="level" operation="backup.create" :params="{}" @ready="ready = true" />
  </CallBox>
</template>
