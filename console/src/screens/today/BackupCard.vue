<script setup lang="ts">
// How old the last backup is, once it is over seven days old or something is wrong with it. The way to
// make one is on its own page, as its passphrase is asked for there.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import SaidWords from '../../components/SaidWords.vue'
import { notActive, pageIn } from '../../levels'
import { dayOfMoment } from '../../days'
import PartCard from './PartCard.vue'
import type { Part } from './parts'

const props = defineProps<{ level: string; part: Part<'backup'> }>()
const problems = computed(() => props.part.is?.problems ?? [])
</script>

<template>
  <PartCard :part="part" title="Last backup">
    <p v-for="(one, at) in problems" :key="at"><SaidWords :text="one.message" />.</p>
    <p v-if="!problems.length" class="muted">{{ part.is?.newest ? `Made ${dayOfMoment(part.is.newest)}.` : 'There is none.' }}</p>
    <div v-if="problems.length"><RouterLink class="button small" :to="pageIn(level, 'storage', 'backups')">{{ notActive(level) ? 'See the backups' : 'Back up…' }}</RouterLink></div>
  </PartCard>
</template>
