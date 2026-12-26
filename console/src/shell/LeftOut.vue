<script setup lang="ts">
// What the answers on the page say besides, once: a level that can't be read leaves its rows out,
// and a list without them looks complete. Where many can't, the page itself is to stay in sight: the
// first few are shown, and the others when they are asked for.
import { computed } from 'vue'
import { once } from '../api'
import WarningList from '../components/WarningList.vue'
import { warned } from '../poll'

const SHOWN = 3
const all = computed(() => once([...warned.values()].flat()))
const folded = computed(() => all.value.slice(SHOWN))
</script>

<template>
  <div v-if="all.length" class="page not-answered" role="status">
    <WarningList :warnings="all.slice(0, SHOWN)" />
    <details v-if="folded.length" class="about"><summary>{{ folded.length }} more like {{ folded.length === 1 ? 'this' : 'these' }}</summary><WarningList :warnings="folded" /></details>
  </div>
</template>
