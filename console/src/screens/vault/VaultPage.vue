<script setup lang="ts">
// Screen 30: a level's profiles, those of production first, each with how its last test went and
// whether it has a secret. Never a value: a secret goes from the OS keyring to the clipboard, and
// is in nothing that the page is given.
import { computed, shallowRef, useTemplateRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import KeyHint from '../../components/KeyHint.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { useFilters } from '../../filters'
import { followLost } from '../../focus'
import { useKey } from '../../keys'
import { labelOf, notActive, pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useKept } from '../../visits'
import { many, number } from '../lakes/words'
import { KEYS } from './keys'
import ProfileForm from './ProfileForm.vue'
import ProfileTable from './ProfileTable.vue'
import type { Changed, Listed, Profile } from './shapes'
import TestBox from './TestBox.vue'
import { inVault, useActs, useClipboard, useForms } from './vault'
import { groupsOf, holds, isArchived, isBeingTested, isLive, lineOf, needsALook } from './words'

const props = defineProps<{ level: string }>()
const router = useRouter()
const level = () => props.level
const name = computed(() => visible(labelOf(props.level)))
const found = shallowRef<Listed | null>(null)
useKept('vault', found)
const all = computed(() => found.value?.profiles ?? [])
const { failure, now } = usePoll<Listed>({
  ask: (signal) => get(inVault(props.level), {}, signal),
  got: (answer) => { found.value = answer },
  every: () => (all.value.some(isBeingTested) ? 3000 : 15_000),
})
const { forms } = useForms(level)
useClipboard(level)
const { test, asking, unask, copy, keep, making } = useActs(level, now)
const live = computed(() => all.value.filter(isLive))
/** Why nothing here can be changed: the tenant is archived, say. */
const fixed = computed(() => notActive(props.level))

const { filters, filtered, pick, clear, typing } = useFilters(['show'], ['text'])
const text = typing('text')
const textBox = useTemplateRef('textBox')
useKey(() => (all.value.length ? KEYS.find : undefined), () => textBox.value?.focus())
const CHIPS = [['', 'All', isLive], ['look', 'Need a look', needsALook], ['archived', 'Archived', isArchived]] as const
const chosen = computed(() => CHIPS.find(([which]) => which === filters.value.show) ?? CHIPS[0])
const among = computed(() => all.value.filter(chosen.value[2]))
const word = computed(() => filters.value.text.toLowerCase())
const rows = computed(() => (word.value ? among.value.filter((one) => holds(one, word.value)) : among.value))
const groups = computed(() => groupsOf(rows.value, chosen.value[0] === 'archived' ? 'gone' : fixed.value ? 'tenant' : 'live'))
const none = computed(() => (word.value
  ? `No profile matches “${visible(filters.value.text)}”${chosen.value[0] ? ` in ${chosen.value[1]}` : ''}`
  : { '': 'Every profile here was archived', look: 'Nothing needs a look: every profile has what it needs and answered its last test', archived: 'No profile here was archived' }[chosen.value[0]]))

// -- its forms --------------------------------------------------------------------------------

const form = shallowRef<{ was?: Profile; like?: Profile; secret?: boolean } | null>(null)
const cannotAdd = computed(() => (forms.value ? null : 'Asking what each platform takes'))
const box = useTemplateRef('box')
const rowOf = (id: string) => box.value?.querySelector<HTMLElement>(`[data-profile="${CSS.escape(id)}"] a`)
async function kept({ name: called }: Changed): Promise<void> {
  const added = !form.value?.was
  form.value = null
  await (added ? router.push(pageIn(props.level, 'vault', called)) : now()) // a new one is tested next: from its page
}
const has = (id: string) => all.value.some((one) => one.id === id)
// a row that goes, by a filter or a change made elsewhere, leaves the focus in the list
followLost(rows, (had) => {
  const id = had.closest<HTMLElement>('[data-profile]')?.dataset.profile
  return (id && has(id) ? rowOf(id) : null) ?? box.value?.querySelector<HTMLElement>('[data-profile] a') ?? textBox.value
})
</script>

<template>
  <section ref="box" class="page">
    <div class="row top">
      <div class="grow">
        <h1>Vault</h1>
        <div class="muted">{{ found ? lineOf(live, name) : `The profiles of ${name}.` }}</div>
      </div>
      <KeyButton v-if="all.length && !fixed" :keys="KEYS.add" look="main" :unavailable="cannotAdd" @press="form = {}">Add a profile</KeyButton>
    </div>
    <div v-if="fixed" class="vault-note">
      <span class="grow">
        <b>{{ fixed }}.</b> A profile here can be looked at. It can’t be edited or archived, and its secret can’t be copied.
        The secret itself is still in the OS keyring: to have it deleted, bring {{ name }} back and archive the profile.
      </span>
      <RouterLink class="button" :to="pageIn(level(), 'tenants', level())">Open Tenants and settings</RouterLink>
    </div>
    <template v-if="all.length">
      <div class="row">
        <label class="field grow">
          <ShapeIcon shape="search" />
          <input ref="textBox" v-model="text" type="search" aria-label="Find a profile" maxlength="200" autocomplete="one-time-code" form="nowhere" placeholder="Find a profile by name, platform, host or user">
          <KeyHint :keys="KEYS.find" />
        </label>
        <div class="row tight" role="group" aria-label="Show">
          <KeyButton v-for="[which, label, is] in CHIPS" :key="which" alike look="chip" :current="chosen[0] === which" @press="pick({ show: which })">{{ label }}<span class="count">{{ number(all.filter(is).length) }}</span></KeyButton>
        </div>
        <KeyButton v-if="filtered" :keys="KEYS.all" @press="clear">Show all</KeyButton>
        <span v-if="filtered && rows.length" class="muted small" role="status">Shows {{ number(rows.length) }} of {{ many(all.length, 'profile') }}</span>
      </div>
      <section v-for="group in groups" :key="group.name" class="vault-group" :aria-label="visible(group.name)">
        <div class="row">
          <span v-if="group.tag === 'prod'" class="vault-prod">PRODUCTION</span>
          <h2>{{ visible(group.name) }}</h2>
          <span class="muted small">{{ visible(group.text) }}</span>
        </div>
        <ProfileTable :level="level()" :group="group" :fixed="fixed" :making="making" @test="test" @copy="copy" @give="form = { was: $event, secret: true }" @again="form = { like: $event }" />
      </section>
      <EmptyState v-if="!rows.length" :title="none">
        <span v-if="!filtered && !fixed">Add one, or look among the archived ones.</span>
      </EmptyState>
    </template>
    <EmptyState v-else-if="found" :title="`${name} has no profiles`">
      <template v-if="!fixed">
        <span>A profile is where a system is and who logs in to it. Its secret goes to the OS keyring, and toft uses it from there. Add the first, then test it.</span>
        <KeyButton :keys="KEYS.add" look="main" :unavailable="cannotAdd" @press="form = {}">Add a profile</KeyButton>
      </template>
    </EmptyState>
    <p v-else-if="!failure" class="muted">Asking for the profiles of {{ name }}…</p>
    <p v-if="found" class="muted small">
      {{ level() === 'personal' ? 'No tenant can read these profiles, and no tenant’s profiles show here.' : 'A profile belongs to its level: Personal’s never show in a tenant.' }}
      A secret is only ever “set” or “not set” here. Reading this page records no run.
    </p>
    <ProfileForm v-if="form && forms" :level="level()" :forms="forms" :was="form.was" :like="form.like" :secret="form.secret" :keep="keep" @cancel="form = null" @kept="kept" />
    <TestBox v-if="asking" :one="asking.one" :asks="asking.asks" @keep="unask" @act="asking && test(asking.one, asking.asks)" />
  </section>
</template>
