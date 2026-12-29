<script setup lang="ts">
// How many calls toft refused as they were typed: no failures, so nothing lists them here, and the runs do.
import { RouterLink } from 'vue-router'
import { pageIn, withQuery } from '../../levels'
import { many } from '../../text'

defineProps<{ level: string; calls?: number }>()
</script>

<template>
  <p v-if="calls" class="muted small">{{ many(calls, 'call') }} {{ calls === 1 ? 'was refused as it was typed' : 'were refused as they were typed' }}: among the <RouterLink :to="withQuery(pageIn(level, 'runs'), { status: 'failed' })">failed runs</RouterLink>.</p>
</template>
