<script setup lang="ts">
// A command, with a button that copies it exactly as it is shown. The slot has what else is done
// with it.
import { visible } from '../../text'
import { attempt, tell } from '../../notices'
import { copyText } from '../../copy'
import KeyButton from '../../components/KeyButton.vue'

const props = defineProps<{ command: string }>()
async function copy(): Promise<void> {
  if (await attempt(() => copyText(props.command, 'the command'))) tell('Copied the command.')
}
</script>

<template>
  <div class="command">
    <code class="grow">{{ visible(command) }}</code>
    <KeyButton alike small @press="copy">Copy<span class="hidden"> {{ visible(command) }}</span></KeyButton>
    <slot />
  </div>
</template>
