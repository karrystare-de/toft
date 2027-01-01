<script setup lang="ts">
// What else there is to do with a tool, under the ⋯ of its line in the list.
import { computed, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import PopList from '../../components/PopList.vue'
import { visible } from '../../text'
import { isKit, type Tool } from './tools'
import RowPin from './RowPin.vue'
import { asLast, saysOf } from './zips'

const props = defineProps<{ level: string; tool: Tool }>()
const emit = defineEmits<{ open: []; get: []; sizes: []; copy: [] }>()
const isOpen = ref(false)
const button = useTemplateRef('button')
const kit = computed(() => isKit(props.tool))
function close(back: boolean): void {
  isOpen.value = false
  if (back) button.value?.focus()
}
function take(what: () => void): void {
  close(true)
  what()
}
</script>

<template>
  <div class="pop">
    <KeyButton ref="button" in-row="menu" small :label="`Menu of ${visible(tool.name)}`" :aria-expanded="isOpen" @press="isOpen = !isOpen">⋯</KeyButton>
    <PopList v-if="isOpen" class="tool-menu" :name="`Menu of ${visible(tool.name)}`" @close="close">
      <KeyButton alike look="bare" @press="take(() => emit('open'))"><span class="grow">Open</span></KeyButton>
      <template v-if="kit">
        <KeyButton act="getZip" look="bare" @press="take(() => emit('get'))"><span class="grow">Get as zip <span class="muted small">{{ saysOf(asLast('')) }}</span></span></KeyButton>
        <KeyButton alike look="bare" @press="take(() => emit('sizes'))"><span class="grow">Another size, another system…</span></KeyButton>
      </template>
      <KeyButton act="copyCall" look="bare" @press="take(() => emit('copy'))"><span class="grow">Copy how to call it</span></KeyButton>
      <RowPin :level="level" :tool="tool" @done="close(true)" />
    </PopList>
  </div>
</template>
