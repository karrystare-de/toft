<script setup lang="ts">
// A moment, in the one form there is: `today 09:58`, with the whole of it on hover. `exact` has the
// seconds, which stand on a run's page alone.
import { computed } from 'vue'
import { type Moment, when, wholeMoment } from '../time'

const props = defineProps<{ at: Moment; exact?: boolean }>()
const whole = computed(() => wholeMoment(props.at))
</script>

<template>
  <time v-if="at" :title="whole" :datetime="whole">{{ when(at, undefined, exact) }}</time><span v-else>–</span>
</template>
