<script setup lang="ts">
// One profile: how its last test went, its settings, what names it and would fail without it,
// whether it has a secret, and its latest runs. Looking at it records no run.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import SaidWords from '../../components/SaidWords.vue'
import StatusPill from '../../components/StatusPill.vue'
import TimeOf from '../../components/TimeOf.vue'
import TimedWords from '../../components/TimedWords.vue'
import { followLost } from '../../focus'
import { labelOf, notActive, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { timed } from '../../time'
import { useTitle } from '../../title'
import { useKept } from '../../visits'
import { openNamed } from '../artifacts/address'
import { number } from '../lakes/words'
import { useVisit } from '../artifacts/visit'
import ArchiveBox from './ArchiveBox.vue'
import ProfileForm from './ProfileForm.vue'
import SecretCard from './SecretCard.vue'
import type { Changed, Naming, OneProfile, Profile } from './shapes'
import TestBox from './TestBox.vue'
import { inVault, isTesting, useActs, useClipboard, useForms } from './vault'
import { isBeingTested, isProd, verdictOf } from './words'

const props = defineProps<{ level: string; profile: string }>()
const router = useRouter()
const level = () => props.level
const levelName = computed(() => visible(labelOf(props.level)))
const page = shallowRef<OneProfile | null>(null)
useKept('profile', page)
const { failure, warnings, now } = usePoll<OneProfile>({
  ask: (signal) => get(inVault(props.level, 'profile', props.profile), {}, signal),
  got: (answer) => { page.value = answer },
  every: () => (page.value && isBeingTested(page.value.profile) ? 3000 : 15_000),
  key: () => props.profile,
  own: 'failure',
})
const gone = computed(() => (failure.value?.code === 'PROFILE_NOT_FOUND' ? failure.value : null))
const one = computed(() => (gone.value ? null : page.value?.profile ?? null))
useTitle(() => one.value?.name)
useVisit(props.level, () => one.value?.artifact_id)
const { forms } = useForms(level)
useClipboard(level)
const { test, asking, unask, copy, archive, keep, makingOf } = useActs(level, now)

const fixed = computed(() => notActive(props.level))
const prod = computed(() => !!one.value && isProd(one.value))
const platform = computed(() => forms.value?.platforms.find(({ name }) => name === one.value?.platform))
const cannotForm = computed(() => (forms.value ? null : 'Asking what each platform takes'))
const about = computed(() => {
  const { archived_at: at, environment: tag } = one.value ?? {}
  if (at) return 'Its settings are kept as they were.'
  if (fixed.value) return 'It can only be looked at.'
  if (prod.value) return 'A test, a change and archiving it ask first.'
  return tag ? `${tag === 'dev' ? 'Development: only' : 'Only'} a session opened in ${tag} can use it.` : `No environment tag: every session of ${levelName.value} can use it.`
})

// -- its last test ----------------------------------------------------------------------------

const testing = computed(() => !!one.value && isTesting(props.level, one.value.name))
const verdict = computed(() => (one.value ? verdictOf(one.value, testing.value) : null))
const head = computed((): { said: string; more: string } => {
  const last = one.value?.last_test
  if (verdict.value?.look === 'running') return { said: 'Testing the connection.', more: 'It logs in and runs one trivial call.' }
  if (!last) return { said: 'Never tested.', more: 'A test logs in, runs one trivial call and reads no row.' }
  if (one.value?.changed) return { said: 'Changed since its last test.', more: 'Test it to see that it still answers.' }
  const at = timed(last.started_at)
  if (last.status !== 'success') return { said: 'It failed its last test.', more: `Tested ${at}.` }
  const took = last.finished_at ? (Date.parse(last.finished_at) - Date.parse(last.started_at)) / 1000 : null
  return {
    said: `It answered ${at}.`,
    more: [
      { set: 'The login worked.', needs_none: 'It opened.' }[one.value?.secret as string],
      took === null ? undefined : `It took ${took < 10 ? took.toFixed(1) : Math.round(took)} s.`,
    ].filter(Boolean).join(' '),
  }
})
const error = computed(() => (verdict.value?.look === 'failed' ? page.value?.error ?? null : null))
const openRun = () => one.value?.last_test && router.push(pageIn(props.level, 'runs', one.value.last_test.run_id))

// -- what it is, and what names it ------------------------------------------------------------

const connector = computed(() => Object.entries(one.value?.connector ?? {}).map(([name, value]) => {
  const usual = platform.value?.fields.find((field) => field.name === name)?.default
  return { name, value: String(value), usual: usual === undefined ? null : String(usual ?? 'none') }
}))
/** What could not be read, and so may name it too. */
const untold = computed(() => warnings.value.filter(({ code }) => code === 'NAMES_NOT_TOLD'))
const placeOf = ({ type, name }: Naming) => (type === 'pipeline' || type === 'preset' || type === 'project' ? openNamed(props.level, type, name) : null)
const namedLine = computed(() => {
  const known = page.value?.total ? 'Each fails when this profile stops working' : untold.value.length ? '' : `Nothing saved in ${levelName.value} names it yet`
  return [known, untold.value.length ? 'Not everything here could be read: see the top of the page' : ''].filter(Boolean).join('. ')
})

// -- changing it ------------------------------------------------------------------------------

/** What the form is of: it stays though the profile goes meanwhile, as what is typed is the reader's. */
const form = shallowRef<{ was?: Profile; like?: Profile; secret?: boolean } | null>(null)
const archiving = shallowRef(false)
const box = useTemplateRef('box')
const start = () => box.value?.querySelector<HTMLElement>('h1')
async function kept({ name }: Changed): Promise<void> {
  const again = !!form.value?.like
  form.value = null
  await (again ? router.push(pageIn(props.level, 'vault', name)) : now())
}
async function putAway(): Promise<void> {
  const was = one.value
  archiving.value = false
  // nothing is at this address any more; the archived one is in the list, among those
  if (was && await archive(was)) await router.replace(pageIn(props.level, 'vault'))
}
followLost(() => [one.value, form.value], start) // the button that had it may be there no more, as after an archive
</script>

<template>
  <section ref="box" class="page">
    <div class="crumbs">
      <RouterLink :to="pageIn(level(), 'vault')">Vault</RouterLink><span>›</span><span class="mono">{{ visible(one?.name ?? profile) }}</span>
    </div>
    <EmptyState v-if="gone" :title="`${levelName} has no profile “${visible(profile)}”`">
      <span>It was archived, or the address has another name. <SaidWords :text="gone.hint ?? ''" /></span>
      <RouterLink class="button" :to="pageIn(level(), 'vault')">See the profiles of {{ levelName }}</RouterLink>
    </EmptyState>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <template v-if="one && page">
      <p v-if="prod" class="vault-bar"><b>PRODUCTION</b> {{ one.archived_at || fixed ? `It was ${levelName}’s live system.` : `This is ${levelName}’s live system. Only a session opened in prod can use it.` }}</p>
      <div v-if="one.archived_at" class="vault-note">
        <span class="grow">
          <b>Archived <TimeOf :at="one.archived_at" />.</b> No call can use it, and its secret was deleted from the OS keyring.
          An archived profile can’t be brought back; its name is free, so you can add it again.
        </span>
        <KeyButton v-if="!fixed" act="add" :unavailable="cannotForm" @press="form = { like: one }">Add it again</KeyButton>
      </div>
      <div v-if="fixed" class="vault-note"><span class="grow"><b>{{ fixed }}.</b> This profile can only be looked at.</span></div>
      <div class="row top" data-del>
        <div class="stack grow query-head">
          <div class="row">
            <LevelDot :personal="level() === 'personal'" />
            <h1 class="mono" tabindex="-1">{{ visible(one.name) }}</h1>
            <span class="pill is-quiet">{{ visible(one.platform) }} profile</span>
            <span class="pill" :class="`class-${one.classification}`">{{ visible(one.classification) }}</span>
          </div>
          <p>{{ visible(about) }}</p>
        </div>
        <template v-if="!one.archived_at && !fixed">
          <KeyButton act="edit" :unavailable="cannotForm" @press="form = { was: one }">Edit</KeyButton>
          <KeyButton act="remove" look="danger" :unavailable="makingOf(one.name)" @press="archiving = true">Archive</KeyButton>
        </template>
      </div>
      <section v-if="!one.archived_at && verdict" class="card vault-verdict" :class="`told-${verdict.look}`" aria-label="Its last test">
        <div class="row">
          <span class="pill" :class="`is-${verdict.look}`">{{ verdict.pill }}</span>
          <span class="grow" role="status"><b><TimedWords :text="head.said" /></b> <TimedWords :text="head.more" /></span>
          <KeyButton v-if="one.last_test" act="openRun" small @press="openRun">Open the run</KeyButton>
          <KeyButton v-if="!fixed" act="check" small look="main" :unavailable="testing ? 'It is being tested' : null" @press="test(one)">
            {{ testing ? 'Testing…' : prod ? 'Test in production…' : one.last_test ? 'Test again' : 'Test it' }}
          </KeyButton>
        </div>
        <ErrorBox v-if="error" :issue="error" />
      </section>
      <div class="cards">
        <div class="stack double-card">
          <section class="card flush" aria-label="Settings">
            <div class="card-head row"><h2>Settings</h2><span class="muted small">Plain text, never a secret</span></div>
            <table class="values" aria-label="Settings"><tbody>
              <tr v-for="(value, name) in one.settings" :key="name"><th scope="row" class="mono">{{ visible(name) }}</th><td class="mono">{{ visible(String(value)) }}</td></tr>
            </tbody></table>
            <p v-if="!Object.keys(one.settings).length" class="card-foot muted small">It has none.</p>
          </section>
          <section v-if="connector.length" class="card flush" aria-label="Connector values">
            <div class="card-head row"><h2>Connector values</h2><span class="muted small">How its driver works; a call can give its own. Changed with <code>toft vault edit {{ visible(one.name) }} --connector NAME=VALUE</code></span></div>
            <table class="values" aria-label="Connector values"><tbody>
              <tr v-for="{ name, value, usual } in connector" :key="name"><th scope="row" class="mono">{{ visible(name) }}</th><td><span class="mono">{{ visible(value) }}</span> <span v-if="usual !== null" class="muted small">instead of {{ visible(usual) }}</span></td></tr>
            </tbody></table>
          </section>
          <section v-if="!one.archived_at" class="card flush" aria-label="What names it">
            <div class="card-head row"><h2>What names it</h2><span class="muted small">{{ namedLine }}</span></div>
            <ul v-if="page.named.length" class="vault-list">
              <li v-for="each in page.named" :key="`${each.type} ${each.name}`">
                <RouterLink v-if="placeOf(each)" class="mono grow" :to="placeOf(each) ?? ''">{{ visible(each.name) }}</RouterLink>
                <span v-else class="mono grow">{{ visible(each.name) }}</span>
                <span class="muted small">{{ each.type }}</span>
              </li>
              <li v-if="page.total > page.named.length" class="muted small">Shows {{ number(page.named.length) }} of {{ number(page.total) }}.</li>
            </ul>
          </section>
        </div>
        <div class="stack">
          <SecretCard :level="level()" :one="one" :what="platform?.form.secret ?? null" :fixed="fixed" :making="makingOf(one.name)" :cannot-give="cannotForm" @copy="copy(one)" @give="form = { was: one, secret: true }" />
          <section class="card flush" aria-label="Latest runs">
            <div class="card-head"><h2>Latest runs</h2></div>
            <ul v-if="page.runs.length" class="vault-list">
              <li v-for="run in page.runs" :key="run.run_id">
                <span class="grow"><RouterLink class="mono" :to="pageIn(level(), 'runs', run.run_id)">{{ run.operation }}</RouterLink><TimeOf class="muted small under" :at="run.started_at" /></span>
                <StatusPill :status="run.status" />
              </li>
            </ul>
            <p v-else class="card-foot muted small">None kept.</p>
          </section>
          <p class="muted small">
            Added <TimeOf :at="one.created_at" />.<template v-if="one.updated_at !== one.created_at && !one.archived_at"> Changed <TimeOf :at="one.updated_at" />.</template>
            Reading this page records no run.
          </p>
        </div>
      </div>
      <ArchiveBox v-if="archiving" :one="one" :level="levelName" :named="page.named" :total="page.total" :untold="untold" @keep="archiving = false" @act="putAway" />
    </template>
    <p v-else-if="!failure" class="muted">Asking for the profile…</p>
    <ProfileForm
      v-if="form && forms" :level="level()" :forms="forms" :was="form.was" :like="form.like" :secret="form.secret" :named="untold.length ? undefined : page?.total"
      :keep="keep" @cancel="form = null" @kept="kept"
    />
    <TestBox v-if="asking" :one="asking.one" :asks="asking.asks" @keep="unask" @act="asking && test(asking.one, asking.asks)" />
  </section>
</template>
