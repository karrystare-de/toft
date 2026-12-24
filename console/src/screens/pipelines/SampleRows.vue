<script setup lang="ts">
// Some rows that a run gave this page: they are in its memory, and nowhere else.
import { computed } from 'vue'
import { Failure } from '../../api'
import DataGrid from '../../components/DataGrid.vue'
import type { Rows, Went } from './shapes'

const props = defineProps<{ label: string; rows: Rows; columns?: Went['columns'] }>()
const NUMBER = /INT|DECIMAL|DOUBLE|FLOAT|NUMERIC|REAL/i
const isMany = /\[\]$|LIST|MAP|STRUCT/i
const columns = computed(() => props.rows.columns.map((name) => {
  const type = props.columns?.find((one) => one.name === name)?.type ?? ''
  return { name, type, kind: NUMBER.test(type) && !isMany.test(type) ? 'number' : 'text' }
}))
async function whole(row: number, column: number): Promise<string> {
  const cell = props.rows.rows[row]?.[column]
  if (cell == null) throw new Failure({ code: 'NO_CELL', message: 'the page has no such cell' })
  return cell
}
</script>

<template>
  <DataGrid :label="label" :columns="columns" :rows="rows.rows" :whole="whole" />
</template>
