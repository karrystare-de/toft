<script setup lang="ts">
// "Save all rows": the form of the operation that writes every row to a file, with what was read
// filled in. It is a call of its own, which reads anew; what came, its sort and what is picked stay
// as they are.
import { computed, shallowRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { notActive } from '../../levels'
import { visible } from '../../text'
import CallBox from '../search/CallBox.vue'
import type { Values } from '../search/form'
import { useLeft } from '../search/left'
import type { Everything, Shown } from './rows'

const props = defineProps<{ level: string; name: string; now: Shown }>()
/** What the open form saves: what was run as it was pressed. */
const all = shallowRef<Everything | null>(null)
const why = computed(() => (props.name.startsWith('personal:')
  ? 'Personal’s table goes to a file of Personal’s: open it there' : notActive(props.level)))
const many = computed(() => {
  const came = props.now.before + props.now.rows.length
  return `${came.toLocaleString('en')} row${came === 1 ? '' : 's'}`
})
const keeps = computed(() => useLeft(props.level, ['save all rows', props.now.ran.all.operation, props.name]))

const FORMATS = ['parquet', 'csv']
const ENDING = new RegExp(`\\.(${FORMATS.join('|')})$`, 'i')
/** The name of the file ends as its format does, when it ended in one. */
const follows = (now: Values, changed: string): Values =>
  (changed === 'format' && FORMATS.includes(String(now.format)) ? { ...now, to_name: String(now.to_name).replace(ENDING, `.${String(now.format)}`) } : now)

interface File { to_scope: string; to_dir: string; to_name: string; action: string }
function said(report: Record<string, unknown>): string {
  const [file] = report.files as [File]
  const [name, where] = [visible(file.to_name), visible([file.to_scope, file.to_dir].filter(Boolean).join('/'))]
  if (file.action === 'skipped') return `${name} is in ${where} already: it stays, and no row was written.`
  const rows = Number(report.rows)
  return `Saved ${rows.toLocaleString('en')} row${rows === 1 ? '' : 's'} as ${name} in ${where}.`
}
</script>

<template>
  <KeyButton act="saveRows" small :unavailable="why" @press="all = now.ran.all">Save all rows…</KeyButton>
  <CallBox
    v-if="all" :level="level" :operation="all.operation" :title="`Save all rows of ${name}`" does="Save them" :filled="{ to_name: `${all.file}_{date}.parquet`, format: 'parquet' }" :sent="all.sent"
    :shown="['format']" :follows="follows" :keeps="keeps" :said="said" @done="all = null"
  >
    <p>{{ all.sql ? 'It runs' : 'The table is read' }} anew: the file gets every row, not only the {{ many }} that came, and they may differ from these.</p>
    <pre v-if="all.sql" class="whole what-runs" tabindex="0" aria-label="What runs">{{ visible(all.sql) }}</pre>
    <p v-if="all.on" class="small">Runs on <b>{{ visible(all.on) }}</b></p>
    <p v-if="all.values?.length" class="small">With the values you gave: <template v-for="([bind, value], at) in all.values" :key="bind">{{ at ? ', ' : '' }}<code>{{ visible(bind) }}</code> is <code>{{ visible(value) }}</code></template></p>
    <template #typed="{ typed }"><p v-if="typed.format === 'csv'" class="small">Excel runs a text that begins like a formula, such as <code>=1+1</code>, when it opens a CSV file.</p></template>
  </CallBox>
</template>
