<script setup lang="ts">
// A zip that is being made, in a line, where its kit's page is not: under the list of tools, and on the page
// of another kit.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { cannotStop, comesIn, type Going, partNamed, saysOf, stopZip } from './zips'

const props = defineProps<{ level: string; going: Going }>()
const comes = computed(() => comesIn(props.going))
const now = computed(() => (comes.value ? `: ${partNamed(comes.value)}` : props.going.step === 'packing' ? ': the zip is being written' : ''))
const far = computed(() => {
  const { got, bytes } = comes.value ?? { got: 0, bytes: 0 }
  return bytes === 0 ? '' : bytes === null ? `${humanSize(got)} so far` : `${humanSize(got)} of ${humanSize(bytes)}`
})
const share = computed(() => (comes.value?.bytes ? Math.min(100, (100 * comes.value.got) / comes.value.bytes) : 0))
</script>

<template>
  <div class="card zip-going">
    <div class="row">
      <span class="grow">The zip of {{ visible(going.kit) }} is being made, {{ saysOf(going) }}{{ now }}</span>
      <span class="muted small">{{ far }}</span>
      <KeyButton act="stopReading" small :unavailable="cannotStop(going)" @press="stopZip(level)">Stop it</KeyButton>
    </div>
    <svg class="bar" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true"><rect width="100" height="4" class="bar-all" /><rect :width="share" height="4" /></svg>
  </div>
</template>
