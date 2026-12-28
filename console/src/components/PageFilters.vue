<script setup lang="ts">
// The filters of a page: in a column beside its list, and where the page has no room for one, behind a button
// at its `FiltersPlace`. There they are drawn as well while they are closed, so that each keeps its key: that
// opens them, and goes to it.
import { computed, nextTick, provide, ref, useTemplateRef, watch } from 'vue'
import { useKey } from '../keys'
import { SHOW_FILTERS, usePageRoom } from '../pageroom'
import KeyButton from './KeyButton.vue'
import ShapeIcon from './ShapeIcon.vue'

/** `on`: what is picked in each; nothing where all is. */
const props = defineProps<{ on: readonly (string | undefined)[] }>()
const picked = computed(() => props.on.filter(Boolean).length)
const { narrow, place } = usePageRoom()
const open = ref(false)
/** Whether it opens to the right: its button stands on the left. */
const isLeft = ref(false)
watch(narrow, () => { open.value = false })
const [button, panel] = [useTemplateRef('button'), useTemplateRef('panel')]

async function show(): Promise<void> {
  if (!narrow.value || open.value) return
  open.value = true
  const [at, row] = [place.value?.querySelector('button'), place.value?.parentElement].map((one) => one?.getBoundingClientRect() ?? new DOMRect()) as [DOMRect, DOMRect]
  isLeft.value = at.left + at.right < row.left + row.right
  await nextTick()
  panel.value?.scrollIntoView?.({ block: 'nearest' })
}
provide(SHOW_FILTERS, show)
function close(): void {
  open.value = false
  button.value?.focus()
}
async function toggle(): Promise<void> {
  if (open.value) return close()
  await show()
  ;(panel.value?.querySelector<HTMLElement>('input:checked') ?? panel.value?.querySelector<HTMLElement>('input, button'))?.focus()
}
function left({ relatedTarget: to }: FocusEvent): void {
  // a dialog, such as the sheet of keys, gives the focus back to it
  if (to instanceof Element ? place.value?.contains(to) || to.closest('dialog') : !document.hasFocus()) return
  open.value = false
}
useKey(() => (open.value ? 'cancel' : undefined), close, { does: () => 'Close the filters', aside: true })
</script>

<template>
  <aside v-if="!narrow" aria-label="Filters"><slot /></aside>
  <Teleport v-else-if="place" :to="place">
    <KeyButton ref="button" act="showFilters" :aria-expanded="open" @press="toggle">
      <ShapeIcon shape="filters" />Filters <span v-if="picked" class="count">{{ picked }} on</span>
    </KeyButton>
    <!-- a press beside its choices gives it the focus, and does not take it out -->
    <div v-show="open" ref="panel" class="filters-panel" :class="{ 'is-left': isLeft }" role="group" aria-label="Filters" tabindex="-1" @focusout="left"><slot /></div>
  </Teleport>
</template>
