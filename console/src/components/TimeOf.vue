<script setup lang="ts">
// A moment, in the one form there is: `today 09:58`, with the whole of it on hover. `exact` has the
// seconds, which stand on a run's page alone.
import { type Moment, when, wholeMoment } from '../time'

const props = defineProps<{ at: Moment; exact?: boolean }>()
</script>

<template>
  <time v-if="props.at" :title="wholeMoment(at)">{{ when(at, undefined, exact) }}</time><span v-else>–</span>
</template>
