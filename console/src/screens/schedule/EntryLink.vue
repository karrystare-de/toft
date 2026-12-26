<script setup lang="ts">
// An entry where it stands: a press opens it on this page, and its address has a tab of its own.
import { computed } from 'vue'
import { pageIn, withQuery } from '../../levels'
import { isPersonals } from '../tasks/tasks'
import { noTime } from './schedule'
import type { Entry } from './shapes'

const props = defineProps<{ level: string; one: Entry; said: string; how?: string; held?: boolean; gone?: boolean; fixed?: boolean }>()
const emit = defineEmits<{ open: [] }>()
const address = computed(() => withQuery(pageIn(props.level, 'schedule', props.one.id), { on: props.one.on }))
</script>

<template>
  <a
    class="entry-link" :class="[isPersonals(one) && level !== 'personal' ? 'is-personals' : `is-${one.kind}`, { 'is-free': noTime(one), 'is-fixed': fixed, 'is-held': held, 'is-gone': gone }]" :href="address"
    :aria-label="said" :aria-describedby="how" :title="said" :draggable="!fixed" @click.exact.prevent="emit('open')"
  ><slot /></a>
</template>
