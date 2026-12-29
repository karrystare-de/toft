<script setup lang="ts">
// Names and their values, as a run stored them: another program's text.
import { shownValue, visible } from '../text'

defineProps<{ values: Record<string, unknown> }>()
</script>

<template>
  <table class="values" aria-label="Names and values">
    <tbody>
      <tr v-for="(value, name) in values" :key="name">
        <th scope="row">{{ visible(String(name)) }}</th>
        <td><div class="value">{{ shownValue(value) }}</div></td>
      </tr>
    </tbody>
  </table>
</template>
