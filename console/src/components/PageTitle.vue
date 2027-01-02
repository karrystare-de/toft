<script setup lang="ts">
// The title of a page, with the pin beside it: every page that can be pinned has this one (`PagePin.vue`).
import { useTemplateRef } from 'vue'
import type { Page } from '../recent'
import PagePin from './PagePin.vue'

defineOptions({ inheritAttrs: false }) // they are the title's own
/** `bare`: without the pin, as while a text is alone on the window. The others are the pin's. */
defineProps<{ bare?: boolean; of?: Page; fixed?: string | null }>()
const heading = useTemplateRef('heading')
defineExpose({ focus: (how?: FocusOptions) => heading.value?.focus(how) })
</script>

<template>
  <div class="title-line"><h1 ref="heading" v-bind="$attrs"><slot /></h1><PagePin v-if="!bare" :of="of" :fixed="fixed" /></div>
</template>
