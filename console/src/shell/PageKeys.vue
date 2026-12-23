<script setup lang="ts">
// The page in here has its keys while `here` says so: two pages side by side have the same ones,
// and the one with the focus takes them. A side's own bar (`bar`) may take a key of the shell's.
import { usePageKeys } from '../keys'

const props = defineProps<{ here: () => boolean; bar?: boolean }>()
usePageKeys(() => props.here(), !props.bar)
</script>

<template><slot /></template>
