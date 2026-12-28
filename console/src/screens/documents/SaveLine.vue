<script setup lang="ts">
// Whether what was typed is kept, in a line that is always there.
import { computed } from 'vue'
import { awayIn, isAwayNow } from '../../api'
import SavedLine from '../../components/SavedLine.vue'
import type { Look } from '../../components/SavedSign.vue'
import { UNTAKEN } from '../../editor/load'
import { focusing } from '../../focusmode'
import { timed } from '../../time'
import type { Keeper } from './keeper'
import type { Document } from './shapes'

/** `why`: what it is read-only for, unless a note over the text says that. The line under the text does, and is
 * hidden in focus mode: then this does. */
const props = defineProps<{ keeper: Keeper; document: Document; readOnly: boolean; why: string | null; elsewhere: boolean }>()
const reason = computed(() => (props.why && focusing.value ? ` · ${props.why}` : ''))
const line = computed<[look: Look, text: string]>(() => {
  const { phase, failure, keptAt, latest, draft, untaken } = props.keeper.state
  if (untaken) return ['bad', UNTAKEN]
  if (phase === 'apart') return ['bad', failure ? 'Not saved yet: what you typed last is only on this page' : 'Not in the document: it was changed elsewhere']
  if (phase === 'failing' && failure && isAwayNow(failure)) return ['bad', `${awayIn(failure)}: what you typed is only on this page`]
  if (phase === 'failing') return ['bad', 'Not saved yet: what you typed is only on this page']
  if (phase === 'sending') return ['busy', 'Saving…']
  if (phase === 'typing') return ['busy', 'Typing: it is saved in a moment']
  if (failure) return ['bad', `Saved as a draft, but in no version: ${failure.message}`]
  if (props.elsewhere) return ['good', `Changed elsewhere, and shown here as it is now${reason.value}`]
  if (keptAt === null) {
    if (props.document.draft) return ['good', `A draft of ${timed(props.document.draft_at)}, in no version yet${reason.value}`]
    return ['good', `Version ${latest}${props.readOnly ? reason.value : ' · it is saved as you type'}`]
  }
  return ['good', `Saved ${timed(keptAt)} · ${draft ? 'a version is kept when you pause' : `it is version ${latest}`}${reason.value}`]
})
</script>

<template>
  <SavedLine :look="line[0]" :text="line[1]" />
</template>
