<script setup lang="ts">
// How a call that was started from its form goes, and what it answered.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import type { Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import RowTable from '../../components/RowTable.vue'
import StatusPill from '../../components/StatusPill.vue'
import ValueTable from '../../components/ValueTable.vue'
import WarningList from '../../components/WarningList.vue'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { useUsual } from '../runs/usual'
import type { Started } from './form'
import { shareOf } from './started'

const props = defineProps<{ level: string; operation: string; started: Started | null; lost: Issue | null }>()
type Row = Record<string, unknown>
const isTable = (value: unknown): value is Row[] =>
  Array.isArray(value) && value.length > 0 && value.every((row) => typeof row === 'object' && row !== null && !Array.isArray(row))
const report = computed(() => Object.entries(props.started?.report ?? {}))
const tables = computed(() => report.value.filter((entry): entry is [string, Row[]] => isTable(entry[1])))
const usual = useUsual(() => props.level, () => (props.started?.ended ? null : props.started?.run_id))
const values = computed(() => Object.fromEntries(report.value.filter(([, value]) => !isTable(value))))
</script>

<template>
  <section class="card double" aria-label="Result" aria-live="polite">
    <div class="row">
      <h2 class="grow">Result</h2>
      <StatusPill v-if="started?.status" :status="started.status" />
      <StatusPill v-else-if="!lost" status="running" />
      <RouterLink v-if="started?.run_id" :to="pageIn(level, 'runs', started.run_id)">Open its run</RouterLink>
    </div>
    <ErrorBox v-if="lost" :issue="lost" />
    <template v-else>
      <p v-if="!started?.ended" class="muted">
        {{ visible(operation) }} is running{{ started?.progress ? `: ${shareOf(started.progress)}` : '' }}. It goes on when you leave this page: Runs and jobs has it, with its log. {{ usual }}
      </p>
      <template v-else>
        <ErrorBox v-for="(issue, at) in started.errors" :key="at" :issue="issue" />
        <WarningList :warnings="started.warnings" />
        <ValueTable v-if="Object.keys(values).length" :values="values" />
      </template>
      <p v-if="!started?.ended && tables.length" class="small">So far:</p>
      <div v-for="[name, rows] in tables" :key="name" class="stack">
        <b class="small">{{ visible(name) }} <span class="count">{{ started?.cut?.[name] ?? rows.length }}</span></b>
        <RowTable :rows="rows" />
        <span v-if="started?.cut?.[name]" class="muted small">The first {{ rows.length }} of {{ started.cut[name] }}: the command line shows them all.</span>
      </div>
      <template v-if="started?.ended">
        <p v-if="started.report === null" class="muted">The answer is too large to show here. The command line shows it all.</p>
        <p v-else-if="!report.length && !started.errors?.length" class="muted">It reported nothing.</p>
      </template>
    </template>
  </section>
</template>
