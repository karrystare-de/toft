<script setup lang="ts">
// Whether what was typed is kept, in a line that is always there.
import { computed, onBeforeUnmount, ref } from 'vue'
import { awayIn, isAwayNow } from '../../api'
import SavedSign from '../../components/SavedSign.vue'
import { UNTAKEN } from '../../editor/load'
import { ago } from '../../time'
import type { Keeper } from './keeper'
import type { Document } from './shapes'

const props = defineProps<{ keeper: Keeper; document: Document; readOnly: boolean; elsewhere: boolean }>()
const now = ref(Date.now())
const clock = window.setInterval(() => { now.value = Date.now() }, 5000)
onBeforeUnmount(() => clearInterval(clock))
const since = (at: number) => {
  const seconds = Math.max(0, Math.round((now.value - at) / 1000))
  return seconds < 5 ? 'just now' : seconds < 60 ? `${seconds} s ago` : ago(new Date(at).toISOString(), new Date(now.value))
}
const line = computed<[look: 'good' | 'busy' | 'bad', text: string]>(() => {
  const { phase, failure, keptAt, latest, draft, untaken } = props.keeper.state
  if (untaken) return ['bad', UNTAKEN]
  if (phase === 'apart') return ['bad', failure ? 'Not saved yet: what you typed last is only on this page' : 'Not in the document: it was changed elsewhere']
  if (phase === 'failing' && failure && isAwayNow(failure)) return ['bad', `${awayIn(failure)}: what you typed is only on this page`]
  if (phase === 'failing') return ['bad', 'Not saved yet: what you typed is only on this page']
  if (phase === 'sending') return ['busy', 'Saving…']
  if (phase === 'typing') return ['busy', 'Typing: it is saved in a moment']
  if (failure) return ['bad', `Saved as a draft, but in no version: ${failure.message}`]
  if (props.elsewhere) return ['good', 'Changed elsewhere, and shown here as it is now']
  if (keptAt === null) {
    if (props.document.draft) return ['good', `A draft of ${ago(props.document.draft_at)}, in no version yet`]
    return ['good', `Version ${latest}${props.readOnly ? '' : ' · it is saved as you type'}`]
  }
  return ['good', `Saved ${since(keptAt)} · ${draft ? 'a version is kept when you pause' : `it is version ${latest}`}`]
})
</script>

<template>
  <span class="save-line muted small"><SavedSign :look="line[0]" />{{ line[1] }}</span>
</template>
