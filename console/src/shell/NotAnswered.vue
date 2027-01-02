<script setup lang="ts">
// What the page asked and got no answer to, each reason once, and one way to ask it all again, also
// what the page says itself; and an error of the page itself. A restore that was started here has its level to itself, so its
// pages wait: that is no error, and says how far it is.
import { computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { failureOf, type Issue, once } from '../api'
import ErrorBox from '../components/ErrorBox.vue'
import KeyButton from '../components/KeyButton.vue'
import { copyText } from '../copy'
import { labelOf } from '../levels'
import { attempt, awayFrom, changed, tell } from '../notices'
import { broken } from '../opened'
import { failing, type Failing, failingHere, type Unkept } from '../poll'
import { goingOn, isRestoring, wrongIn } from '../screens/storage/backups'
import { visible } from '../text'
import { inPage, isAway } from '../undos'

const route = useRoute()
const level = computed(() => String(route.params.level ?? ''))
const name = computed(() => visible(labelOf(level.value)))
const restoring = computed(() => (isRestoring(level.value) ? goingOn(level.value, name.value) : null))
/** What another level's things are called, and why one of them is not kept, is said in that level alone. */
function saysHere({ failure, on }: Failing): Issue {
  const there = on?.(level.value || null)
  return there ? { code: failure.code, message: there.text, hint: there.hint } : failure
}
const reasons = computed(() => once([...failing.values()].filter(({ failure }) => wrongIn(level.value, failure)).map(saysHere)))
/** Whether there is anything to ask again: also what a part of the page says itself it has no answer to. */
const canAsk = computed(() => [...failing.values(), ...failingHere.values()].some(({ failure, now }) => now && wrongIn(level.value, failure)))
/** What it kept from being answered is asked again as it ends, and is no error until then. */
watch(restoring, (now, was) => {
  if (now || !was) return
  for (const those of [failing, failingHere]) {
    for (const [poll, { failure, now: ask }] of [...those]) {
      if (failure.code !== 'LEVEL_BUSY') continue
      those.delete(poll)
      void ask?.()
    }
  }
})
// what was typed for a thing that is gone, say: this page alone has it, and no page of the thing shows it
const unkept = computed(() => [...failing.values()].flatMap(({ typed }) => typed ?? []))
const whatOf = ({ level: its, name: of }: Unkept) => (isAway({ level: its }, level.value || null) ? `What you typed in ${visible(labelOf(its))}` : `What you typed for ${of}`)
async function copy({ level: its, name: of, text }: Unkept): Promise<void> {
  if (await attempt(() => copyText(text(), 'it'))) tell(`Copied what you typed for ${of}.`, { on: awayFrom(its, 'what was typed was copied.') })
}
function letGo({ level: its, name: of, letGo: go }: Unkept): void {
  changed(`Let go of what you typed for ${of}`, inPage(its, 'what was typed was discarded', go()))
}
function again(): void {
  for (const { now } of [...failing.values(), ...failingHere.values()]) void now?.()
}
</script>

<template>
  <p v-if="restoring" class="note" role="status">{{ restoring }} The pages of {{ name }} wait until it is done; the other levels go on.</p>
  <section v-if="broken || reasons.length || canAsk" class="page not-answered">
    <ErrorBox v-if="broken" :issue="failureOf(broken)" />
    <ErrorBox v-for="reason in reasons" :key="reason.code + reason.message" :issue="reason" />
    <div v-for="one in unkept" :key="one.level + one.name" class="row">
      <span>{{ whatOf(one) }} is on this page only.</span>
      <KeyButton alike small @press="copy(one)">Copy it</KeyButton>
      <KeyButton alike small @press="letGo(one)">Let it go</KeyButton>
    </div>
    <div v-if="canAsk" class="row"><KeyButton act="tryAgain" @press="again">Try again</KeyButton><span v-if="!reasons.length">Not all of this page got an answer.</span></div>
  </section>
</template>
