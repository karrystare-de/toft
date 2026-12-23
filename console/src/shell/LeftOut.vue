<script setup lang="ts">
// What the answers on the page say besides, once: a level that can't be read leaves its rows out,
// and a list without them looks complete.
import { computed } from 'vue'
import { once } from '../api'
import WarningList from '../components/WarningList.vue'
import { warned } from '../poll'

const all = computed(() => once([...warned.values()].flat()))
</script>

<template>
  <div v-if="all.length" class="page not-answered" role="status"><WarningList :warnings="all" /></div>
</template>
