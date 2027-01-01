<script setup lang="ts">
// The line of that menu that pins the tool's page, or takes the pin off: only while the menu is open is it
// known what is pinned.
import { computed } from 'vue'
import { inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { notActive } from '../../levels'
import { attempt, changed } from '../../notices'
import { lookAgain, usePages } from '../../pages'
import { visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import type { Tool } from './tools'

const props = defineProps<{ level: string; tool: Tool }>()
const emit = defineEmits<{ done: [] }>()
const { pages } = usePages(() => props.level)
const page = computed(() => `commands/${props.tool.name}`)
/** Null until that is known. */
const isPinned = computed(() => pages.value && pages.value.pins.some((pin) => pin.page === page.value))
async function turn(): Promise<void> {
  const { level, tool: { name } } = props
  const [what, said] = isPinned.value ? ['unpin', 'Unpinned'] : ['pin', 'Pinned']
  const body = { page: page.value, ...(isPinned.value ? {} : { title: name }) }
  emit('done')
  let answer: Told = {}
  const look = () => lookAgain(level)
  if (await attempt(async () => (answer = await post<Told>(inLevel(level, 'pages', what), body)))) changed(`${said} ${visible(name)} (artifacts.views).`, takenBack(answer, look))
  await look()
}
</script>

<template>
  <KeyButton act="pin" look="bare" :unavailable="notActive(level) ?? (isPinned === null ? 'It is not known yet whether it is pinned' : null)" @press="turn"><span class="grow">{{ isPinned ? 'Take the pin off' : 'Pin it in the menu' }}</span></KeyButton>
</template>
