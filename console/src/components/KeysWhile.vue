<script setup lang="ts">
// A part of a page that is kept while it does not show (a tab, with `v-show`): its keys do nothing
// then.
import { useKeysWhile } from '../keys'

const props = defineProps<{ here: boolean }>()
useKeysWhile(() => props.here)
</script>

<template><slot /></template>
