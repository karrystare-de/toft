<script setup lang="ts">
// The page in here has its keys while `here` says so: two pages side by side have the same ones,
// and the one with the focus takes them. A side's own bar (`bar`) may take a key of the shell's.
// The page in `pane` has the keys of its rows too (`rows.ts`), what stays over them (`heads.ts`) and its room
// (`pageroom.ts`), and one without a filter goes to its rows on the filter's key.
import { useHeads } from '../heads'
import { useKey, usePageKeys } from '../keys'
import { useRoom } from '../pageroom'
import { type RowKeys, useRowKeys } from '../rows'

const props = defineProps<{ here: () => boolean; bar?: boolean; pane?: () => HTMLElement | null }>()
usePageKeys(() => props.here(), !props.bar)
const { toFirst, isWayIn, toLast }: Partial<RowKeys> = props.pane ? useRowKeys(props.pane) : {}
if (props.pane) {
  useHeads(props.pane)
  useRoom(props.pane)
}
useKey(() => (toFirst ? 'filter' : undefined), () => toFirst?.(), { does: () => 'To the first row', enabled: isWayIn, spare: true })
defineExpose({ toLast: () => !!toLast?.() })
</script>

<template><slot /></template>
