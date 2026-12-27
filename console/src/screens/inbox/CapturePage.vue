<script setup lang="ts">
// The address of quick capture (screen 3): the box is over whatever shows, so this opens it over the
// Inbox that it saves to.
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { notActive, pageIn } from '../../levels'
import { capturing } from './capturing'

const props = defineProps<{ level?: string }>()
const router = useRouter()
onMounted(async () => {
  await router.replace(pageIn(props.level ?? null, 'inbox'))
  const to = props.level ?? 'personal'
  if (!notActive(to)) capturing.value = { level: to, fromGlobal: !props.level }
})
</script>

<template><section class="page"><h1>Quick capture</h1></section></template>
