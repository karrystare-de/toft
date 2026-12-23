<script setup lang="ts">
// Screen 33, storage usage: what each kind of scope takes, the trash, and the biggest scopes. The
// size of each scope is on the scopes' own page.
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { labelOf, notActive, pageIn, start } from '../../levels'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import CallBox from '../search/CallBox.vue'
import CommandLine from './CommandLine.vue'
import { useLook } from './doctor'
import { countAgain, KINDS, oldestOf, touch, useScopes } from './scopes'
import SizesNote from './SizesNote.vue'
import StorageHead from './StorageHead.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const storage = useScopes(props.level)
const doctor = useLook(props.level)
const { found, used, failure } = storage

const CALLED: Record<string, string> = {
  folder: 'Folders', project: 'Projects', lake: 'Lakes', runtime: 'Runtimes', store: 'Package store', temp: 'Temp scopes',
}
const bars = computed(() => {
  const scopes = found.value?.scopes ?? []
  const rows = KINDS.map((kind) => {
    const of = scopes.filter((scope) => scope.kind === kind)
    return { name: CALLED[kind] ?? kind, count: of.length, bytes: of.reduce((sum, { bytes }) => sum + (bytes ?? 0), 0) }
  })
  const trash = found.value?.trash
  return [...rows, { name: 'Trash', count: trash?.entries ?? 0, bytes: trash?.bytes ?? 0 }]
    .map((row) => ({ ...row, share: used.value ? (100 * row.bytes) / used.value : 0 }))
})
const biggest = computed(() =>
  [...found.value?.scopes ?? []].filter(({ bytes }) => bytes).sort((a, b) => (b.bytes ?? 0) - (a.bytes ?? 0)).slice(0, 5))
const problems = computed(() => found.value?.scopes.filter(({ size_problem: problem }) => problem).length ?? 0)
const emptying = ref(false)
const cannotEmpty = computed(() => notActive(props.level) ?? (found.value?.trash.entries ? null : 'It is empty'))
const gc = computed(() => `${start.value?.toft ?? 'toft'} --tenant ${props.level} storage gc`)
</script>

<template>
  <section class="page">
    <StorageHead :level="level" :storage="storage" :doctor="doctor" />
    <CallBox v-if="emptying" :level="level" operation="storage.gc" :filled="{ older_than: '0d' }" :then="touch" @done="emptying = false" />
    <div v-if="found" class="cards">
      <section class="card double" aria-label="Storage used, by kind">
        <div class="row"><b class="total">{{ humanSize(used ?? 0) }}</b><span class="muted">used by {{ name }}{{ found.left ? ' so far' : '' }}, by scope kind</span></div>
        <table class="bars" aria-label="Storage used, by kind">
          <thead class="hidden"><tr><th scope="col">Kind</th><th scope="col">Share</th><th scope="col">Size</th></tr></thead>
          <tbody>
            <tr v-for="bar in bars" :key="bar.name">
              <th scope="row">{{ bar.name }} <span class="count">{{ bar.count }}</span></th>
              <td :title="`${bar.share.toFixed(1)}% of what ${name} uses`">
                <svg class="bar" viewBox="0 0 100 8" preserveAspectRatio="none" role="img" :aria-label="`${bar.share.toFixed(1)}%`">
                  <rect width="100" height="8" class="bar-all" /><rect :width="bar.share" height="8" />
                </svg>
              </td>
              <td>{{ humanSize(bar.bytes) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="problems" class="small"><span class="pill is-partial">not all of it</span> The size of {{ problems }} scope{{ problems === 1 ? '' : 's' }} could not be told, or leaves something out: <RouterLink :to="pageIn(level, 'storage')">Scopes</RouterLink> says which.</p>
        <SizesNote :left="found.left" :at="oldestOf(found.scopes)" @again="countAgain(level)" />
        <p class="muted small">
          Runtimes, the package store and temp scopes can be made again, or are thrown away.
          <template v-if="level !== 'personal'">Personal’s scopes are not counted here: they are Personal’s.{{ ' ' }}</template>
          <code>toft storage show SCOPE --size</code> says the same of one scope.
        </p>
      </section>
      <div class="stack">
        <section class="card" aria-label="Biggest scopes">
          <h2>Biggest scopes</h2>
          <div v-for="scope in biggest" :key="scope.id" class="row">
            <RouterLink class="mono grow" :to="pageIn(level, 'storage', 'scopes', scope.name)">{{ visible(scope.name) }}</RouterLink><span class="muted">{{ humanSize(scope.bytes ?? 0) }}</span>
          </div>
          <p v-if="!biggest.length" class="muted">{{ found.left ? 'They are being counted.' : 'No scope holds anything yet.' }}</p>
        </section>
        <section class="card" aria-label="Trash">
          <h2>Trash <span class="count">{{ humanSize(found.trash.bytes) }}</span></h2>
          <p v-if="found.trash.entries" class="muted" :title="wholeMoment(found.trash.oldest)">
            {{ found.trash.entries }} trashed {{ found.trash.entries === 1 ? 'entry' : 'entries' }}, the oldest from {{ ago(found.trash.oldest) }}.
          </p>
          <p v-else class="muted">Nothing is in the trash. What <code>toft storage trash</code> takes away waits here until it is emptied.</p>
          <template v-if="!notActive(level)">
            <p class="muted">This empties it of what is older than 7 days:</p>
            <CommandLine :command="gc" />
          </template>
          <div><KeyButton keys="Alt+E" look="danger" :unavailable="cannotEmpty" @press="emptying = true">Empty trash…</KeyButton></div>
        </section>
      </div>
    </div>
    <p v-else-if="!failure" class="muted">Asking for the scopes of {{ name }}…</p>
  </section>
</template>
