<script setup lang="ts">
// "Start here" on the page of a tenant: whether its Today shows it, and a way to have it back once it was
// dismissed. How much of it is there is said, and never what: this page stands in the other levels too.
import { computed, shallowRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { get, inLevel } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { pageIn } from '../../levels'
import { attempt, changed } from '../../notices'
import { askAgain, usePoll } from '../../poll'
import { visible } from '../../text'
import { inPage } from '../../undos'
import type { StartCounts } from '../today/shapes'
import { putAway } from '../today/start'

/** `fixed`: this page changes nothing, as in Global. `own`: it is of the tenant itself, which alone says why it can't be told. */
const props = defineProps<{ name: string; fixed?: boolean; own?: boolean }>()
const { name } = props // the page is made anew for each
const router = useRouter()
const card = shallowRef<StartCounts | null>(null)
const { failure } = usePoll<StartCounts>({
  ask: (signal) => get(inLevel(name, 'today', 'start', 'counts'), {}, signal),
  got: (answer) => { card.value = answer },
  every: () => 60_000,
})
const isAway = computed(() => card.value?.shows && card.value.put_away)
const said = computed(() => {
  const { shows, there = 0, total = 0, not_known: unknown = 0, lacking } = card.value ?? {}
  if (there === total) return `All ${total} are there, so there is nothing to show.${lacking ? ' One of them still needs something before it is of use: its own page says what.' : ''}`
  const done = `${there} of ${total} done${unknown ? `, and ${unknown === 1 ? 'one' : unknown} can’t be told now` : ''}.`
  if (shows) return `${isAway.value ? 'You put this card away' : 'It stands on Today'}. ${done}`
  return `${done} ${there + unknown === total ? 'Nothing is known to be missing, so it doesn’t show.' : 'It shows in an active tenant only.'}`
})

const { alone, making } = useOneAtATime()
const showAgain = () => alone(async () => {
  if (!await attempt(() => putAway(name, false))) return
  changed('Start here shows again.', inPage(name, 'Start here was brought back', () => putAway(name, true).finally(askAgain)))
  await router.push(pageIn(name, 'today'))
})
</script>

<template>
  <section v-if="!card || card.total" class="card" aria-label="Start here">
    <div class="row">
      <h2 class="grow">Start here</h2>
      <KeyButton v-if="isAway && !fixed" act="showAgain" look="main" :unavailable="making" @press="showAgain">Show it again</KeyButton>
      <RouterLink v-else-if="card?.shows && !isAway" class="button" :to="pageIn(name, 'today')">Open Today</RouterLink>
    </div>
    <ErrorBox v-if="failure && own" :issue="failure" />
    <p v-else-if="failure && !card" class="muted">What {{ visible(name) }} has can’t be told now.</p>
    <p v-if="card">{{ said }}</p>
    <p v-else-if="!failure" class="muted">Asking what {{ visible(name) }} has…</p>
  </section>
</template>
