<script setup lang="ts">
// The weekly review that waits to be finished: how many entries of it are left to plan or to drop, and the
// way there. The page has this card only while one waits.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { pageIn } from '../../levels'
import { many } from '../tasks/tasks'
import { numberOf } from '../weekly/week'
import PartCard from './PartCard.vue'
import type { Part } from './parts'

const props = defineProps<{ level: string; part: Part<'review'> }>()
const is = computed(() => props.part.is)
/** What is left; nothing, only when all of it was read. */
const left = computed(() => (is.value?.left ? `: ${many(is.value.left, 'entry is', 'entries are')} left to plan or drop` : props.part.whole ? ': nothing is left to plan or drop' : ''))
const title = computed(() => (is.value?.week ? `${is.value.over ? 'Last' : 'This'} week’s review` : 'Weekly review'))
</script>

<template>
  <PartCard :part="part" :title="title">
    <template v-if="is?.week">
      <p>Week {{ numberOf(is.week) }} is not finished{{ left }}.</p>
      <div><RouterLink class="button small" :to="is.over ? pageIn(level, 'review', is.week) : pageIn(level, 'review')">{{ is.left || !part.whole ? 'Go on with it' : 'Finish it' }}</RouterLink></div>
    </template>
  </PartCard>
</template>
