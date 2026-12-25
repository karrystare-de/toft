<script setup lang="ts">
// The page in here has its keys while `here` says so: two pages side by side have the same ones,
// and the one with the focus takes them. A side's own bar (`bar`) may take a key of the shell's.
// The page in `pane` has the keys of its rows too (`rows.ts`), and one without a filter goes to them on
// the filter's key.
import { useKey, usePageKeys } from '../keys'
import { useRows } from '../rows'

const props = defineProps<{ here: () => boolean; bar?: boolean; pane?: () => HTMLElement | null }>()
usePageKeys(() => props.here(), !props.bar)
const { toFirst, isWayIn } = props.pane ? useRows(props.pane) : {}
useKey(() => (toFirst ? 'filter' : undefined), () => toFirst?.(), { does: () => 'To the first row', enabled: isWayIn, spare: true })
</script>

<template><slot /></template>
