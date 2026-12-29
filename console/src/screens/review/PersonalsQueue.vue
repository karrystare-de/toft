<script setup lang="ts">
// In a tenant: how many things wait in Personal's own queue, and the way there. Never which.
import { ref } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { usePoll } from '../../poll'
import { number } from '../../text'

const waiting = ref(0)
usePoll<{ waiting: number }>({
  ask: (signal) => get(inLevel('personal', 'review-queue', 'counts'), {}, signal),
  got: (answer) => { waiting.value = answer.waiting },
  every: () => 60_000,
})
</script>

<template>
  <RouterLink v-if="waiting" :to="asItIs(pageIn('personal', 'review-queue'))">Personal has {{ number(waiting) }} of its own</RouterLink>
</template>
