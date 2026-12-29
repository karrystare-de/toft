<script setup lang="ts">
// The rows of an answer as a table: another program's text, a column for each name there is.
import { computed } from 'vue'
import { shownValue, visible } from '../text'

const props = defineProps<{ rows: Record<string, unknown>[] }>()
const columns = computed(() => [...new Set(props.rows.flatMap((row) => Object.keys(row)))])
</script>

<template>
  <div class="scroll">
    <table class="rows" aria-label="Rows">
      <thead><tr><th v-for="column in columns" :key="column" scope="col">{{ visible(column) }}</th></tr></thead>
      <tbody>
        <tr v-for="(row, at) in rows" :key="at">
          <td v-for="column in columns" :key="column"><div class="value">{{ shownValue(row[column]) }}</div></td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
