<script setup lang="ts">
// The line of that menu that pins the tool's page, or takes the pin off, as the button beside that page's title does.
import KeyButton from '../../components/KeyButton.vue'
import { useOverPage } from '../../keys'
import { usePagePin } from '../../pinning'
import type { Tool } from './tools'

const props = defineProps<{ level: string; tool: Tool }>()
const emit = defineEmits<{ done: [] }>()
const { its, cannot, turn } = usePagePin({ of: () => ({ level: props.level, page: `commands/${props.tool.name}`, title: props.tool.name }) })
useOverPage(() => 'pin') // the one beside the title of the list has no key meanwhile
function take(): void {
  turn()
  emit('done')
}
</script>

<template>
  <KeyButton act="pin" look="bare" :unavailable="cannot" @press="take"><span class="grow">{{ its ? 'Take the pin off' : 'Pin it in the menu' }}</span></KeyButton>
</template>
