<script setup lang="ts">
// What the page asked and got no answer to, each reason once, and one way to ask it all again;
// and an error of the page itself.
import { computed } from 'vue'
import { failureOf } from '../api'
import ErrorBox from '../components/ErrorBox.vue'
import KeyButton from '../components/KeyButton.vue'
import { broken } from '../opened'
import { failing } from '../poll'

const reasons = computed(() => {
  const all = [...failing.values()].map(({ failure }) => failure)
  return [...new Map(all.map((failure) => [`${failure.code} ${failure.message}`, failure])).values()]
})
function again(): void {
  for (const { now } of [...failing.values()]) void now()
}
</script>

<template>
  <section v-if="broken || reasons.length" class="page not-answered">
    <ErrorBox v-if="broken" :issue="failureOf(broken)" />
    <ErrorBox v-for="reason in reasons" :key="reason.code + reason.message" :issue="reason" />
    <div v-if="reasons.length"><KeyButton keys="Alt+T" @press="again">Try again</KeyButton></div>
  </section>
</template>
