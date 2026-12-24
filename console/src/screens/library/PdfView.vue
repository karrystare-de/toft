<script setup lang="ts">
// A PDF in the browser's own viewer. It runs apart from the page: what is in the file reaches
// neither the page nor its address. A link in it takes the whole tab away, though, and nothing
// stops the viewer from that, so the browser asks before the page goes while the focus is in the
// viewer: a click or a key in it puts it there first.
import { onBeforeUnmount, onMounted, useTemplateRef } from 'vue'

defineProps<{ address: string; name: string }>()
const frame = useTemplateRef('frame')
const ask = (event: BeforeUnloadEvent) => {
  if (frame.value && document.activeElement === frame.value) event.preventDefault()
}
onMounted(() => { window.addEventListener('beforeunload', ask) })
onBeforeUnmount(() => { window.removeEventListener('beforeunload', ask) })
defineExpose({ focus: () => frame.value?.focus() })
</script>

<template>
  <iframe ref="frame" class="pdf" :src="address" :title="name" referrerpolicy="no-referrer" />
</template>
