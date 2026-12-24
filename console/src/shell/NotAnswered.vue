<script setup lang="ts">
// What the page asked and got no answer to, each reason once, and one way to ask it all again;
// and an error of the page itself. A restore that was started here has its level to itself, so its
// pages wait: that is no error, and says how far it is.
import { computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { failureOf, once } from '../api'
import ErrorBox from '../components/ErrorBox.vue'
import KeyButton from '../components/KeyButton.vue'
import { labelOf } from '../levels'
import { broken } from '../opened'
import { failing } from '../poll'
import { goingOn, underWay } from '../screens/storage/backups'
import { visible } from '../text'

const route = useRoute()
const level = computed(() => String(route.params.level ?? ''))
const name = computed(() => visible(labelOf(level.value)))
const restoring = computed(() => (underWay.get(level.value)?.what === 'backup.restore' ? goingOn(level.value, name.value) : null))
const reasons = computed(() => once([...failing.values()].map(({ failure }) => failure).filter(({ code }) => !(restoring.value && code === 'LEVEL_BUSY'))))
/** What it kept from being answered is asked again as it ends, and is no error until then. */
watch(restoring, (now, was) => {
  if (now || !was) return
  for (const [poll, { failure, now: ask }] of [...failing]) {
    if (failure.code !== 'LEVEL_BUSY') continue
    failing.delete(poll)
    void ask()
  }
})
function again(): void {
  for (const { now } of [...failing.values()]) void now()
}
</script>

<template>
  <p v-if="restoring" class="note" role="status">{{ restoring }} The pages of {{ name }} wait until it is done; the other levels go on.</p>
  <section v-if="broken || reasons.length" class="page not-answered">
    <ErrorBox v-if="broken" :issue="failureOf(broken)" />
    <ErrorBox v-for="reason in reasons" :key="reason.code + reason.message" :issue="reason" />
    <div v-if="reasons.length"><KeyButton keys="Alt+T" @press="again">Try again</KeyButton></div>
  </section>
</template>
