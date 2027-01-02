<script setup lang="ts">
// Some rows that a run gave this page: they are in its memory, and nowhere else.
import { computed } from 'vue'
import DataGrid from '../../components/DataGrid.vue'
import type { Rows, Went } from './shapes'

const props = defineProps<{ level: string; label: string; rows: Rows; columns?: Went['columns'] }>()
const NUMBER = /^(U?(TINY|SMALL|BIG|HUGE)INT|U?INTEGER|BIGNUM|FLOAT|DOUBLE|DECIMAL\(\d+,\d+\))$/ // DuckDB's own names, whole
const columns = computed(() => props.rows.columns.map((name) => {
  const type = props.columns?.find((one) => one.name === name)?.type ?? ''
  return { name, type, kind: NUMBER.test(type) ? 'number' : 'text' }
}))
</script>

<template>
  <DataGrid :level="level" :label="label" :columns="columns" :rows="rows.rows" />
</template>
