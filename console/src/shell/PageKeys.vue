<script setup lang="ts">
// The page in here has its keys while `here` says so: two pages side by side have the same ones,
// and the one with the focus takes them. A side's own bar (`bar`) may take a key of the shell's.
// The page in `pane` has the keys of its rows too (`rows.ts`).
import { useKey, usePageKeys } from '../keys'
import { useRows } from '../rows'

const props = defineProps<{ here: () => boolean; bar?: boolean; pane?: () => HTMLElement | null }>()
usePageKeys(() => props.here(), !props.bar)
const { alone, toFirst } = props.pane ? useRows(props.pane) : {}
useKey(() => (alone?.value ? 'filter' : undefined), () => toFirst?.(), { does: () => 'To the first row' })
</script>

<template><slot /></template>
