<script setup lang="ts">
// The menu in a narrow window: over the page, which nothing can be pressed in meanwhile (`inert`, in
// `App.vue`). The keys of the shell and the letters after G go on, as in the menu beside the page. It closes
// as a page opens, which has the focus then; else what had it before has it again.
import { onMounted, onUnmounted, useTemplateRef, watch } from 'vue'
import { useRoute } from 'vue-router'
import { giveBack } from '../focus'
import { openedBy, useKey, useOwnKeys } from '../keys'
import { drawer } from '../menu'
import SideNav from './SideNav.vue'

const props = defineProps<{ level: string | null; page: () => HTMLElement | null }>()
useOwnKeys()
const box = useTemplateRef('box')
const before = openedBy()
let isLeft = false // for a page
const close = () => { drawer.value = false }
function toPage(): void {
  isLeft = true
  close()
}
const route = useRoute()
watch(() => route.path, toPage)
/** A link that the browser opens in a tab of its own leads nowhere here. */
function follow({ target, defaultPrevented }: Event): void {
  if (defaultPrevented && target instanceof Element && target.closest('a[href]')) toPage()
}

useKey(() => 'cancel', close, { does: () => 'Close the menu', aside: true })
onMounted(() => (box.value?.querySelector<HTMLElement>('[aria-current=page]') ?? box.value?.querySelector<HTMLElement>('summary, a.nav'))?.focus())
onUnmounted(() => (isLeft ? props.page()?.focus({ preventScroll: true }) : giveBack(before)))
</script>

<template>
  <!-- a wheel over what is beside it would scroll the page -->
  <div ref="box" class="menu-over" role="dialog" aria-modal="true" aria-label="Menu" @click.self="close" @wheel.self.prevent>
    <SideNav :level="level" @click="follow" />
  </div>
</template>
