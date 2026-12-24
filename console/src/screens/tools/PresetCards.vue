<script setup lang="ts">
// The presets to run, those that ran last first.
import { computed, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { followLost } from '../../focus'
import { pageIn } from '../../levels'
import PresetCard from './PresetCard.vue'
import { byUse, usePresets } from './presets'

const props = defineProps<{ level: string }>()
const { presets, now } = usePresets(() => props.level)
const SHOWN = 8
const shown = computed(() => byUse(presets.value ?? []).slice(0, SHOWN))
const box = useTemplateRef('box')
followLost(shown, () => box.value?.querySelector('a')) // it was archived elsewhere
</script>

<template>
  <section ref="box" class="group" aria-label="Your presets">
    <div class="row">
      <h2>Your presets</h2>
      <RouterLink v-if="presets && presets.length > SHOWN" class="small" :to="pageIn(level, 'presets')">All {{ presets.length }} presets</RouterLink>
    </div>
    <div v-if="shown.length" class="preset-cards">
      <article v-for="one in shown" :key="one.id" class="card"><PresetCard :level="level" :one="one" named @saved="now" /></article>
    </div>
    <div v-else-if="presets" class="none">No presets yet. Fill in a form below and press “Save as preset…”: next time it is one click here.</div>
  </section>
</template>
