<script setup lang="ts">
// How many captures wait to be sorted, and the last three.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import KeyHint from '../../components/KeyHint.vue'
import { notActive, pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { visible } from '../../text'
import { many } from '../tasks/tasks'
import PartCard from './PartCard.vue'
import type { Part } from './parts'

const props = defineProps<{ level: string; part: Part<'inbox'> }>()
const is = computed(() => props.part.is)
</script>

<template>
  <PartCard :part="part" title="Inbox">
    <template v-if="is?.total">
      <p>{{ many(is.total, 'capture waits', 'captures wait') }} to be sorted.</p>
      <div v-for="one in is.captures" :key="one.id" class="day-capture small"><span class="muted">{{ visible(one.kind) }}</span><span class="day-cut">{{ visible(one.name) }}</span></div>
      <div><RouterLink class="button small" :to="asItIs(pageIn(level, 'inbox'))">{{ notActive(level) ? 'See them' : 'Sort now' }}</RouterLink></div>
    </template>
    <p v-else-if="part.whole" class="muted">Nothing waits to be sorted.<template v-if="!notActive(level)"> Capture a thought from anywhere with <KeyHint act="capture" said />.</template></p>
  </PartCard>
</template>
