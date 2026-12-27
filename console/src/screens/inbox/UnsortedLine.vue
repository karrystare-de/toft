<script setup lang="ts">
// On the page of a thing that waits in the Inbox: that it does, and one press that files it as it is.
import { useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import type { useChanges } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { followGone } from '../../focus'
import { pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { visible } from '../../text'
import type { Sorted } from './shapes'

const props = defineProps<{
  level: string
  of: { id: string; name: string }
  /** Why nothing of it can be changed here. */
  fixed: string | null
  change: ReturnType<typeof useChanges>['change']
}>()
const line = useTemplateRef('line')
followGone(() => line.value) // the button goes with its line
const file = () => props.change<Sorted>(['inbox', 'sort'], { captures: [props.of.id] }, `${visible(props.of.name)} is sorted: it is in the Inbox no more (inbox.sort)`)
</script>

<template>
  <div ref="line" class="row tight">
    <span class="pill is-quiet">unsorted</span>
    <span class="muted small">It waits in the <RouterLink :to="asItIs(pageIn(level, 'inbox'))">Inbox</RouterLink> to be sorted.</span>
    <KeyButton alike small :unavailable="fixed" @press="file">File it as it is</KeyButton>
  </div>
</template>
