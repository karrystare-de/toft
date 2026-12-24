<script setup lang="ts">
// The presets of one operation: each opens its own page, with the form filled in.
import { computed, useTemplateRef } from 'vue'
import { followLost } from '../../focus'
import PresetCard from './PresetCard.vue'
import { usePresets } from './presets'

const props = defineProps<{ level: string; operation: string }>()
const { presets, now } = usePresets(() => props.level)
const mine = computed(() => presets.value?.filter(({ operation }) => operation === props.operation) ?? null)
const box = useTemplateRef('box')
followLost(mine, () => box.value?.querySelector('a')) // it was archived elsewhere
defineExpose({ now })
</script>

<template>
  <section ref="box" class="card" aria-label="Presets of it">
    <h2>Presets of it</h2>
    <PresetCard v-for="one in mine" :key="one.id" :level="level" :one="one" @saved="now" />
    <span v-if="mine && !mine.length" class="muted">None yet. Fill in the form and save it as one.</span>
  </section>
</template>
