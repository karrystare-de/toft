<script setup lang="ts">
// The presets of one operation: each opens its own page, with the form filled in.
import { computed, ref, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import LevelDot from '../../components/LevelDot.vue'
import { followLost } from '../../focus'
import { notActive, pageIn } from '../../levels'
import { visible } from '../../text'
import { givenEachTime, isPersonals, usePresets } from './presets'
import UsePreset from './UsePreset.vue'

const props = defineProps<{ level: string; operation: string }>()
const { presets, now } = usePresets(() => props.level)
const mine = computed(() => presets.value?.filter(({ operation }) => operation === props.operation) ?? null)
const using = ref<string | null>(null)
const box = useTemplateRef('box')
followLost(mine, () => box.value?.querySelector('a')) // it was archived elsewhere
defineExpose({ now })
</script>

<template>
  <section ref="box" class="card" aria-label="Presets of it">
    <h2>Presets of it</h2>
    <div v-for="one in mine" :key="one.id" class="row apart">
      <div class="grow">
        <div class="named">
          <LevelDot :personal="isPersonals(one) || level === 'personal'" :read-only="isPersonals(one)" />
          <RouterLink class="mono strong" :to="pageIn(level, 'presets', one.name)">{{ visible(one.name) }}</RouterLink>
        </div>
        <div v-if="one.description" class="muted small clamped">{{ visible(one.description) }}</div>
        <div class="muted small">{{ visible(givenEachTime(one)) }}</div>
      </div>
      <KeyButton v-if="isPersonals(one)" alike small :unavailable="notActive(level)" @press="using = one.name">Use here<span class="hidden">: {{ visible(one.name) }}</span></KeyButton>
      <RouterLink v-else class="button small" :to="pageIn(level, 'presets', one.name)">Fill in<span class="hidden">: {{ visible(one.name) }}</span></RouterLink>
    </div>
    <span v-if="mine && !mine.length" class="muted">None yet. Fill in the form and save it as one.</span>
    <UsePreset v-if="using" :level="level" :name="using" @saved="now" @done="using = null" />
  </section>
</template>
