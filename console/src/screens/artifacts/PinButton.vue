<script setup lang="ts">
// "Pin" in the head of a thing's page: it stands first on the Knowledge home and in Ctrl+K from then on,
// in the level that it was pinned in. Of Personal's that is the tenant which shows it, and nothing of
// Personal changes.
import { useChanges } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { notActive } from '../../levels'
import { visible } from '../../text'
import type { Visit } from './visit'

const props = defineProps<{ level: string; of: { id: string; name: string }; visit: Visit }>()
const { pinned, look } = props.visit
const { change, making } = useChanges(() => props.level, look)
const press = () => (pinned.value
  ? change(['views', 'unpin'], { id: props.of.id }, `Unpinned ${visible(props.of.name)} (artifacts.views).`)
  : change(['views', 'pin'], { id: props.of.id }, `Pinned ${visible(props.of.name)} (artifacts.views).`))
</script>

<template>
  <KeyButton act="pin" :unavailable="notActive(level) ?? (pinned === null ? 'It is not known yet whether it is pinned' : making)" @press="press">{{ pinned ? 'Unpin' : 'Pin' }}</KeyButton>
</template>
