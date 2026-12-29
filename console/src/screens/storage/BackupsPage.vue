<script setup lang="ts">
// Screen 33, Backups: the level's backups, and making, restoring and pruning them. Each shows first
// what it would do (a dry run), above its operation's own form.
import { computed, ref, shallowRef } from 'vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { labelOf, notActive } from '../../levels'
import { humanSize } from '../../size'
import { number, visible } from '../../text'
import CallBox from '../search/CallBox.vue'
import type { Values } from '../search/form'
import BackupPlan from './BackupPlan.vue'
import { goingOn, holdsOf, telling, underWay, useBackups } from './backups'
import { useLook } from './doctor'
import { touch, useScopes } from './scopes'
import type { Backup } from './shapes'
import StorageHead from './StorageHead.vue'

const props = defineProps<{ level: string }>()
const { level } = props // the page is made anew for each
const name = computed(() => visible(labelOf(props.level)))
const storage = useScopes(props.level)
const doctor = useLook(props.level)
const backups = useBackups(props.level)
const { found } = backups

const PAGE = 50
const shown = ref(PAGE)
const rows = computed(() => found.value?.backups.slice(0, shown.value) ?? [])

const asked = shallowRef<{ operation: string; title: string; does: string; filled: Values; shown: string[] } | null>(null)
const ACTS = { create: 'Back up now', restore: 'Restore', prune: 'Prune', delete: 'Delete' }
const ready = ref(false)
/** The optional params that a restore of `backup` is asked for. */
const askedOf = (backup: Backup): string[] => [...(backup.needs_passphrase ? ['without_secrets'] : []), ...(backup.left_out ? ['incomplete'] : [])]
/** Whether nothing but its secrets is gone from its folder: a restore can leave those out. */
const lostSecrets = (backup: Backup): boolean => backup.gone === 'secrets.tftvault'
const filledOf = (backup: Backup): Values => ({ name: backup.name, ...(lostSecrets(backup) ? { without_secrets: 'yes' } : {}) })
const goneOf = (backup: Backup): string =>
  `Gone from its folder: ${visible(backup.gone ?? '')}. ${lostSecrets(backup) ? 'It can only be restored without the logins’ passwords and keys' : 'It can’t be restored'}.`
/** What of the form changes what the plan says: whether the secrets come back. */
const planned = ({ without_secrets: without }: Record<string, unknown>) => (without ? { without_secrets: true } : {})
/** `shown`: the optional params that this one is asked for. */
function ask(verb: keyof typeof ACTS, title: string, filled: Values = {}, shown: string[] = []): void {
  ready.value = false
  asked.value = { operation: `backup.${verb}`, title, does: ACTS[verb], filled, shown }
}

const going = computed(() => goingOn(props.level, name.value))
const cannot = computed(() => notActive(props.level) ?? going.value)

const counted = (n: number) => `${n} backup${n === 1 ? '' : 's'}`
/** What came of a call, in words. */
const said = (operation: string) => (report: Record<string, unknown>): string => {
  const [of, its] = [name.value, visible(String(report.name ?? ''))]
  if (operation === 'backup.create') return `Backed up ${of} as ${its} (backup.create).`
  if (operation === 'backup.restore') return `Restored ${of} from ${its} (backup.restore). As it was, it is kept as ${visible(String(report.replaced_level ?? ''))}.`
  if (operation === 'backup.prune') return `Pruned ${counted(Number(report.deleted ?? 0))} (backup.prune). Deleted backups can’t be restored.`
  return `Deleted ${its} (backup.delete).`
}
</script>

<template>
  <section class="page">
    <StorageHead :level="level" :storage="storage" :doctor="doctor" :backups="backups" />
    <CallBox
      v-if="asked" :key="asked.title" :level="level" :operation="asked.operation" :title="asked.title" :does="asked.does" :filled="asked.filled" :shown="asked.shown" fixed :waits="!ready"
      :then="touch" :said="said(asked.operation)" :see="telling(level, asked.operation)" @done="asked = null"
    >
      <template #default="{ typed }"><BackupPlan :level="level" :operation="asked.operation" :params="{ ...asked.filled, ...planned(typed) }" @ready="ready = true" /></template>
    </CallBox>
    <div class="row">
      <p v-if="found" class="grow">
        Backups of <b>{{ name }}</b> go to <code>{{ visible(found.dir) }}</code>; prune keeps the last {{ found.keep_last }}.
        Each holds the level’s catalogs, its files and its logins. Only the passwords and other secrets in it are encrypted,
        with a passphrase you choose: whoever can read the folder can read the rest. toft keeps the passphrase nowhere: without it a restore brings back
        everything but the logins’ passwords and keys.
      </p>
      <p v-else class="grow muted">Asking for the backups of {{ name }}…</p>
      <KeyButton alike :unavailable="cannot" @press="ask('prune', `Prune backups of ${name}`)">Prune…</KeyButton>
      <KeyButton act="backUp" look="main" :unavailable="cannot" @press="ask('create', `Back up ${name} now`)">Back up now</KeyButton>
    </div>
    <p v-if="going && underWay.get(level)?.what !== 'backup.restore'" class="note" role="status">{{ going }}</p>
    <div v-if="rows.length" class="scroll">
      <table class="backups" :aria-label="`Backups of ${name}`">
        <thead>
          <tr><th v-for="head in ['Backup', 'Made', 'Size', 'Holds']" :key="head" scope="col">{{ head }}</th><th scope="col"><span class="hidden">Action</span></th></tr>
        </thead>
        <tbody>
          <tr v-for="backup in rows" :key="backup.name" :data-row="backup.name">
            <td>
              <span class="mono">{{ visible(backup.name) }}</span>
              <div v-if="backup.replaced || backup.elsewhere || backup.ahead || !backup.whole" class="under">
                <span v-if="backup.replaced" class="pill" title="The level as it was before a restore. Prune never deletes it.">replaced by a restore</span>
                <span v-if="backup.elsewhere" class="pill" title="Made in another TOFT_HOME, or on another machine. Prune never deletes it.">made elsewhere</span>
                <span v-if="backup.ahead" class="pill" title="A clock was wrong. Prune never deletes it, and doctor does not count it.">dated later than now</span>
                <span v-if="backup.gone" class="pill is-partial" :title="goneOf(backup)">not whole any more</span>
                <span v-if="backup.left_out" class="pill is-partial" title="A file could not be copied, or a job’s files were not in place yet: the run that made it says which.">lacks {{ backup.left_out }}</span>
              </div>
            </td>
            <td class="muted"><TimeOf :at="backup.made_at" /></td>
            <td>{{ humanSize(backup.bytes) }}</td>
            <td class="muted small">{{ holdsOf(backup) }}</td>
            <td>
              <div v-if="!notActive(level)" class="row ends">
                <KeyButton alike small :unavailable="going" @press="ask('restore', `Restore ${visible(backup.name)}?`, filledOf(backup), askedOf(backup))">Restore… <span class="hidden">{{ visible(backup.name) }}</span></KeyButton>
                <KeyButton v-if="backup.replaced || backup.elsewhere" alike small look="danger" :unavailable="going" @press="ask('delete', `Delete ${visible(backup.name)}?`, { name: backup.name })">Delete… <span class="hidden">{{ visible(backup.name) }}</span></KeyButton>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <EmptyState v-else-if="found" :title="`No backups of ${name} yet`">
      <span v-if="!notActive(level)">Press Back up now, or run <TypedCommand :command="`--tenant ${level} backup create`" />.</span>
    </EmptyState>
    <div v-if="found && found.backups.length > rows.length" class="row">
      <KeyButton act="showMore" @press="shown += PAGE">More backups</KeyButton><span class="muted small" data-rest>{{ number(rows.length) }} of {{ number(found.backups.length) }} shown</span>
    </div>
    <p v-if="rows.length" class="muted small">
      A restore puts the whole level back as it was, and needs it to itself: close its notebooks and wait for its jobs first. Its pages
      here say so while it runs; the other levels go on.
    </p>
  </section>
</template>
