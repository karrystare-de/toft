<script setup lang="ts">
// Beside a page's title: it pins the page at the top of its level's menu, or takes the pin off. A page that shows
// another level's thing pins it in the level that it is open in. Nothing shows on a page that is not pinned, as
// Global's.
import { usePagePin } from '../pinning'
import type { Page } from '../recent'
import KeyButton from './KeyButton.vue'
import ShapeIcon from './ShapeIcon.vue'

/** `of`: what has the title, where that is not the page of the address. `fixed`: why it can't be pinned now, as it is
 * in the trash. */
const props = defineProps<{ of?: Page; fixed?: string | null }>()
const { page, its, cannot, turn } = usePagePin({ of: () => props.of, fixed: () => props.fixed })
</script>

<template>
  <KeyButton v-if="page" act="pin" look="icon" small class="pin-it" :class="{ 'is-pinned': its }" :label="its ? 'Take the pin off this page' : 'Pin this page'" :unavailable="cannot" @press="turn">
    <ShapeIcon shape="pin" />
  </KeyButton>
</template>
