<script setup lang="ts">
// The link to what is pinned or was opened lately, wherever a list has it. A pin of what is gone for good leads
// nowhere: it says so, is taken off, and offers the search.
import { RouterLink, useRouter } from 'vue-router'
import type { Kept, Pin } from '../pages'
import { usePinning } from '../pinning'
import { wayTo } from '../quicks'

defineOptions({ inheritAttrs: false }) // they are the link's own
const props = defineProps<{ level: string; one: Kept }>()
const emit = defineEmits<{ go: [] }>()
const router = useRouter()
const { openGone } = usePinning(() => props.level)
function go(event: MouseEvent, navigate: (event: MouseEvent) => unknown): void {
  if (props.one.gone) {
    event.preventDefault()
    openGone(props.one as Pin, router)
  } else void navigate(event)
  emit('go')
}
</script>

<template>
  <RouterLink v-slot="{ href, navigate }" :to="wayTo(level, one)" custom>
    <a v-bind="$attrs" :href="href" @click="go($event, navigate)"><slot /></a>
  </RouterLink>
</template>
