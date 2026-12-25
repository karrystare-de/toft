<script setup lang="ts">
// The key of an act, as the keyboard shows it; or `keys` that a part of the page takes itself.
import { type Act, ACTS } from '../acts'
import { shownKeys } from '../keys'

/** `said`: read out too, where no button beside it says its key. */
const props = defineProps<({ act: Act; keys?: never } | { keys: string; act?: never }) & { said?: boolean }>()
const shown = () => shownKeys(props.act ? ACTS[props.act] : props.keys ?? '')
</script>

<template>
  <span class="keys" :aria-hidden="said ? undefined : 'true'"><kbd v-for="key in shown()" :key="key">{{ key }}</kbd></span>
</template>
