<script setup lang="ts">
// What else there is to do with a tool, under the ⋯ of its line in the list. There is one of these, for the
// line that has it open, as the list is long.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import PopList from '../../components/PopList.vue'
import { visible } from '../../text'
import { isKit, type Tool } from './tools'
import RowPin from './RowPin.vue'
import { asLast, saysOf } from './zips'

const props = defineProps<{ level: string; tool: Tool }>()
/** `close`: with the focus back on the ⋯. */
const emit = defineEmits<{ close: [back: boolean]; open: []; get: []; sizes: []; copy: [] }>()
const kit = computed(() => isKit(props.tool))
function take(what: () => void): void {
  emit('close', true)
  what()
}
</script>

<template>
  <PopList class="tool-menu" :name="`Menu of ${visible(tool.name)}`" @close="(back) => emit('close', back)">
    <KeyButton alike look="bare" @press="take(() => emit('open'))"><span class="grow">Open</span></KeyButton>
    <template v-if="kit">
      <KeyButton act="getZip" look="bare" @press="take(() => emit('get'))"><span class="grow">Get as zip <span class="muted small">{{ saysOf(asLast('')) }}</span></span></KeyButton>
      <KeyButton alike look="bare" @press="take(() => emit('sizes'))"><span class="grow">Another size, another system…</span></KeyButton>
    </template>
    <KeyButton act="copyCall" look="bare" @press="take(() => emit('copy'))"><span class="grow">Copy how to call it</span></KeyButton>
    <RowPin :level="level" :tool="tool" @done="emit('close', true)" />
  </PopList>
</template>
