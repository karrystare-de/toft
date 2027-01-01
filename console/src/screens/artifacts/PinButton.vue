<script setup lang="ts">
// "Pin" in the head of a thing's page: it stands first on the Knowledge home and in Ctrl+K from then on,
// in the level that it was pinned in. Of Personal's that is the tenant which shows it, and nothing of
// Personal changes.
import { computed } from 'vue'
import type { Failure } from '../../api'
import { useChanges } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { notActive } from '../../levels'
import { tell, tellFailure } from '../../notices'
import { lookAgain, usePages } from '../../pages'
import { visible } from '../../text'

const props = defineProps<{ level: string; of: { id: string; name: string } }>()
const { pages } = usePages(() => props.level)
/** Null until that is known. */
const pinned = computed(() => pages.value && pages.value.pins.some(({ id }) => id === props.of.id))
const { change, making } = useChanges(() => props.level, () => lookAgain(props.level))
/** It was unpinned elsewhere meanwhile, as somebody wanted here too: that is no failure to them. */
const isSoAlready = (failure: Failure): void => (failure.code === 'VIEW_NOT_FOUND' ? tell('Nothing changed: it was so already.') : tellFailure(failure))
const press = () => (pinned.value
  ? change(['pages', 'unpin'], { id: props.of.id }, `Unpinned ${visible(props.of.name)} (artifacts.views).`, isSoAlready)
  : change(['pages', 'pin'], { id: props.of.id }, `Pinned ${visible(props.of.name)} (artifacts.views).`))
</script>

<template>
  <KeyButton act="pin" :unavailable="notActive(level) ?? (pinned === null ? 'It is not known yet whether it is pinned' : making)" @press="press">{{ pinned ? 'Unpin' : 'Pin' }}</KeyButton>
</template>
