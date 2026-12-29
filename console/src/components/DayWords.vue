<script setup lang="ts">
// Which day each date word of a call is: "`@yesterday` is 24 Dec". One word is said once, also when
// two of its values have it. With its year, but where `now` is given and it is that of today.
import { computed } from 'vue'
import { monthDay } from '../days'
import { visible } from '../text'

export interface DayOfWord { name: string; word: string; day: string }
const props = defineProps<{ dates: DayOfWord[]; now?: string }>()
const said = computed(() => [...new Map(props.dates.map(({ word, day }) => [word, day])).entries()])
</script>

<template>
  <template v-for="([word, day], n) in said" :key="word">{{ n ? ', ' : '' }}<span class="day-said"><code>{{ visible(word) }}</code> is <b>{{ monthDay(day, now ?? '') }}</b></span></template>
</template>
