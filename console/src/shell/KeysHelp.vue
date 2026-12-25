<script setup lang="ts">
// F1, and ? where nothing is typed: the keys that work now, on a sheet over whatever is open.
import { shallowRef } from 'vue'
import { type KeyGroup, keysNow, useKey, useKeysAnywhere } from '../keys'
import { onTop } from '../modal'
import KeySheet from './KeySheet.vue'

/** `of`: what the page with the focus is called. */
const props = defineProps<{ of: () => string }>()
const sheet = shallowRef<{ of: string; groups: KeyGroup[] } | null>(null)
useKeysAnywhere()
function toggle(): void {
  const over = onTop.value?.getAttribute('aria-label') ?? undefined
  sheet.value = sheet.value ? null : { of: over ?? props.of(), groups: keysNow(over) }
}
const does = () => 'These keys'
useKey(() => 'keys', toggle, { does })
useKey(() => 'keysToo', toggle, { does })
defineExpose({ toggle })
</script>

<template>
  <KeySheet v-if="sheet" v-bind="sheet" @close="sheet = null" />
</template>
