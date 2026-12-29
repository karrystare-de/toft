<script setup lang="ts">
// A table's versions, the newest first: when each was made, how, and by which run, and the rows of an
// older one. Never what an operation was given: that can hold values of the table.
import { computed, watch } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import TypedCommand from '../../components/TypedCommand.vue'
import { pageIn } from '../../levels'
import { MOST, useSortedList } from '../../list'
import { number, visible } from '../../text'
import { wholeMoment } from '../../time'
import { carry } from '../queries/carried'
import type { Table, Version, Versions } from './shapes'
import { inSql, whyNoSql } from './statement'
import { bare, maker, readInTenant } from './words'

const props = defineProps<{ level: string; table: Table }>()
const { rows, more, failure, loadingMore, full, loadMore, now } = useSortedList({
  question: () => ({ table: props.table.table }),
  ask: async ({ table }, limit, signal) => {
    const found = await get<Versions>(inLevel(props.level, 'lakes', 'table', table, 'history'), { limit }, signal)
    return { rows: found.versions, more: found.more }
  },
  every: () => 60_000, // the page beside it sees a new version, and has it asked for at once
})
watch(() => props.table.version, () => void now())
const theirs = computed(() => props.table.table !== bare(props.table.table))
const earlier = computed(() => readInTenant(`${bare(props.table.table)}@${Math.max(0, props.table.version - 1)}`))
const noSql = computed(() => whyNoSql(props.table))
const router = useRouter()
/** Its rows, in the grid of the Scratch page: the statement over them says which version they are of. */
function read({ version, at }: Version): Promise<void> {
  const name = props.table.table
  const sql = `-- ${name} as it was: version ${version}${at ? `, ${wholeMoment(at)}` : ''}\nselect * from ${inSql(name, version)}`
  return carry(router, props.level, { sql, from: name, runs: true })
}
</script>

<template>
  <div class="stack">
    <div v-if="rows.length" class="scroll">
      <table class="versions" aria-label="Versions">
        <thead><tr><th scope="col">Version</th><th scope="col">When</th><th scope="col">Operation</th><th scope="col" class="amount">Rows written</th><th scope="col">Made by</th><th v-if="!theirs && !noSql" scope="col"><span class="hidden">Its rows</span></th></tr></thead>
        <tbody>
          <tr v-for="one in rows" :key="one.version" :data-row="one.version">
            <td><b>{{ one.version }}</b> <span v-if="one.version === table.version" class="pill is-running">now</span></td>
            <td><TimeOf :at="one.at" /></td>
            <td class="mono">{{ visible(one.operation ?? '–') }}</td>
            <td class="amount">{{ one.rows === null ? '–' : number(one.rows) }}</td>
            <td><template v-if="one.run_id">{{ one.maker ? `${visible(maker(one.maker))} ` : '' }}</template><RouterLink v-if="one.run_id" class="mono" :to="pageIn(table.level, 'runs', one.run_id)">{{ visible(one.run_id) }}</RouterLink><span v-else>outside toft: no run made it</span></td>
            <td v-if="!theirs && !noSql">
              <template v-if="one.version !== table.version">
                <span v-if="one.readable === false" class="muted small" title="A vacuum takes the files that only older versions have">its files are gone</span>
                <KeyButton v-else alike small @press="read(one)">Read these rows</KeyButton>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!failure" class="muted">Asking for its versions…</p>
    <div v-if="more && rows.length" class="row">
      <KeyButton v-if="!full" act="showMore" :unavailable="loadingMore ? 'They are on their way' : null" @press="loadMore">Older versions</KeyButton>
      <span v-else class="small"><b>The list stops at {{ number(MOST) }} versions.</b> <TypedCommand :command="`--tenant ${table.level} dataset history ${bare(table.table)} --limit N`" /> shows more.</span>
    </div>
    <p v-if="rows.length && noSql && table.version" class="muted small">{{ noSql }}. An older version is read by its number: <TypedCommand :command="`--tenant ${table.level} dataset fetch-all ${table.table}@${table.version - 1}`" /></p>
    <p v-if="rows.length && theirs" class="muted small">Read an earlier one by its number, in a notebook: <code>{{ visible(earlier) }}</code></p>
  </div>
</template>
