<script setup lang="ts">
// F1, and ? where nothing is typed: the keys that work now, on a sheet over whatever is open.
import { shallowRef } from 'vue'
import { ACTS } from '../acts'
import { type KeyGroup, keysNow, useKey, useKeysAnywhere } from '../keys'
import { onTop } from '../modal'
import { GO_TO } from './going'
import KeySheet from './KeySheet.vue'

/** `of`: what the page with the focus is called. */
const props = defineProps<{ of: () => string; level: string | null }>()
const sheet = shallowRef<{ of: string; groups: KeyGroup[]; letters: string | null } | null>(null)
useKeysAnywhere()
function toggle(): void {
  const over = onTop.value?.getAttribute('aria-label') ?? undefined
  const groups = keysNow(over)
  const now = groups.some(({ lines }) => lines.some(({ keys }) => keys === ACTS.goTo))
  const later = !now && groups.some(({ later: waits }) => waits?.includes(`${ACTS.goTo}, ${GO_TO}`))
  sheet.value = sheet.value ? null : { of: over ?? props.of(), groups, letters: now ? '' : later ? ', once you are out of here' : null }
}
const does = () => 'These keys'
useKey(() => 'keys', toggle, { does })
useKey(() => 'keysToo', toggle, { does })
defineExpose({ toggle })
</script>

<template>
  <KeySheet v-if="sheet" v-bind="sheet" :level="level" @close="sheet = null" />
</template>
