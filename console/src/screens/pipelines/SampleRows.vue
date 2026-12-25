<script setup lang="ts">
// Some rows that a run gave this page: they are in its memory, and nowhere else.
import { computed } from 'vue'
import DataGrid from '../../components/DataGrid.vue'
import type { Rows, Went } from './shapes'

const props = defineProps<{ label: string; rows: Rows; columns?: Went['columns'] }>()
const NUMBER = /INT|DECIMAL|DOUBLE|FLOAT|NUMERIC|REAL/i
const isMany = /\[\]$|LIST|MAP|STRUCT/i
const columns = computed(() => props.rows.columns.map((name) => {
  const type = props.columns?.find((one) => one.name === name)?.type ?? ''
  return { name, type, kind: NUMBER.test(type) && !isMany.test(type) ? 'number' : 'text' }
}))
</script>

<template>
  <DataGrid :label="label" :columns="columns" :rows="rows.rows" />
</template>
