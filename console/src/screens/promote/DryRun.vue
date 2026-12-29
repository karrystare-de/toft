<script setup lang="ts">
// The dry run: what would be copied, what was found in it, and each copy to change or to leave
// out, until nothing is open and the copies can be confirmed.
import { computed, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import EmptyState from '../../components/EmptyState.vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import WarningList from '../../components/WarningList.vue'
import { pageIn } from '../../levels'
import { many as counted, visible } from '../../text'
import CopyPanel from './CopyPanel.vue'
import type { Promote } from './store'
import type { Thing } from './shapes'
import { isTitle, saidOf, typeOf } from './words'
import { isChanged, stateOf } from './work'

const props = defineProps<{ promote: Promote }>()
const emit = defineEmits<{ others: []; scan: []; confirm: [] }>()
const { level, work, now, verdict, shown, running, failure, unanswered, warnings } = props.promote
const name = visible(level)
const picked = computed(() => work.value.picked)
const said = computed(() => saidOf(verdict.value, name))
const busy = computed(() => (running.value === 'scan' ? 'The scan still runs' : running.value === 'copy' ? 'They are being copied' : null))
const cannot = computed(() => {
  if (busy.value) return busy.value
  const { is } = verdict.value
  if (is === 'out') return 'Everything is left out'
  return is === 'stale' ? 'Scan again first' : is === 'clean' ? null : 'Something is still open'
})

// a scan takes away what was found, and leaving a thing out its fields, with the focus in them
const [verdictBox, panel] = [useTemplateRef('verdictBox'), useTemplateRef('panel')]
watch(work, (is, was) => {
  if (document.activeElement !== document.body) return
  const to = is.scan === was.scan ? panel.value?.heading : verdictBox.value
  to?.focus({ preventScroll: true })
}, { flush: 'post' })

/** What each is, in a word: what the last scan found, or that it was changed since. */
function pillOf({ id }: Thing): { word: string; look: string } {
  const [state, copy] = [stateOf(now.value, id), work.value.scan?.copies[id]]
  switch (state) {
    case 'out': return { word: 'left out', look: '' }
    case 'stale': return { word: copy ? 'changed: scan again' : 'to scan', look: 'is-partial' }
    case 'findings': return { word: counted(copy?.count ?? 0, 'finding'), look: 'is-failed' }
    case 'problem': return { word: 'can’t be copied', look: 'is-failed' }
    case 'name': return { word: 'name to change', look: 'is-failed' }
    default: return { word: isChanged(work.value, id) ? 'clean, changed' : 'clean', look: 'is-success' }
  }
}
</script>

<template>
  <section class="page">
    <div class="crumbs"><RouterLink :to="pageIn(level, 'promote')">Promote</RouterLink><span>›</span><span>Dry run</span></div>
    <h1>Dry run: nothing is copied yet</h1>
    <ErrorBox v-if="unanswered" :issue="unanswered"><span>It goes on all the same: this page asks again by itself.</span></ErrorBox>
    <ErrorBox v-if="failure" :issue="failure">
      <template v-if="!work.scan">
        <span>What you picked, in its order:</span>
        <ol class="steps">
          <li v-for="thing in picked" :key="thing.id">
            <span class="row">{{ visible(typeOf(thing)) }} {{ visible(thing.name) }}
              <KeyButton alike small :unavailable="busy" @press="promote.drop(thing.id)">Take it off <span class="hidden">{{ visible(thing.name) }}</span></KeyButton></span>
          </li>
        </ol>
        <span class="row">
          <KeyButton act="scan" look="main" @press="emit('scan')">Scan them again</KeyButton>
          <KeyButton alike @press="emit('others')">Pick others</KeyButton>
        </span>
      </template>
    </ErrorBox>
    <template v-if="work.scan">
      <div ref="verdictBox" class="card verdict" tabindex="-1" :class="`is-${verdict.is}`">
        <span class="pill">{{ said.word }}</span>
        <span class="grow" role="status"><b>{{ said.head }}</b> {{ said.text }}</span>
        <span class="row">
          <KeyButton act="scan" :look="verdict.is === 'stale' ? 'main' : 'plain'" :unavailable="busy" @press="emit('scan')">{{ running === 'scan' ? 'Scanning…' : 'Scan again' }}</KeyButton>
          <KeyButton act="doIt" :look="verdict.is === 'stale' ? 'plain' : 'main'" :unavailable="cannot" @press="emit('confirm')">
            {{ running === 'copy' ? 'Copying…' : verdict.going ? `Confirm: copy ${counted(verdict.going, 'thing')}` : 'Confirm' }}
          </KeyButton>
        </span>
      </div>
      <WarningList :warnings="warnings" />
      <!-- what is copied now is no more to be changed -->
      <div class="dry-run" :inert="running === 'copy'">
        <div class="group things">
          <h2 class="choices-name">What would be copied</h2>
          <div class="things-list">
            <KeyButton v-for="thing in picked" :key="thing.id" alike class="thing" :current="thing.id === shown?.id" @press="promote.show(thing.id)">
              <span :class="{ mono: !isTitle(thing.type) }" class="strong">{{ visible(thing.name) }}</span>
              <span class="row tight"><span class="muted small">{{ visible(typeOf(thing)) }}</span> <span class="pill" :class="pillOf(thing).look">{{ pillOf(thing).word }}</span></span>
            </KeyButton>
          </div>
          <RouterLink class="small" :to="pageIn(level, 'promote')">Pick others</RouterLink>
        </div>
        <CopyPanel v-if="shown" ref="panel" :promote="promote" :thing="shown" />
      </div>
      <p class="muted small">
        <template v-if="work.scan.runId">The dry run is a run of {{ name }}: <RouterLink :to="pageIn(level, 'runs', work.scan.runId)">open it</RouterLink>.
          It keeps what kinds of finding there were, never a credential. </template>Your changes are to the copy; the original stays as it is.
      </p>
    </template>
    <EmptyState v-else-if="running" :title="`Looking through ${counted(picked.length, 'thing')} for what is ${name}’s…`">
      <span>Nothing is copied. You can leave this page: what was found is here when you come back.</span>
    </EmptyState>
  </section>
</template>
