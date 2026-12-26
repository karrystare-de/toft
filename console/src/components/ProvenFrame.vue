<script setup lang="ts">
// A frame with a page of the console's own in it: there is none while another program could be at the
// console's address (`proven.ts`). `held` is told of the frame, and of null once it is gone.
import { shallowRef } from 'vue'
import { useProven } from '../proven'

const props = defineProps<{ address: string; held?: (frame: HTMLIFrameElement | null) => void }>()
const { at, came } = useProven(() => props.address)
const frame = shallowRef<HTMLIFrameElement | null>(null)
function hold(one: unknown): void {
  const now = one instanceof HTMLIFrameElement ? one : null
  if (now === frame.value) return
  frame.value = now
  props.held?.(now)
}
defineExpose({ frame })
</script>

<template>
  <iframe v-if="at" :ref="hold" :src="at" referrerpolicy="no-referrer" @load="came" />
</template>
