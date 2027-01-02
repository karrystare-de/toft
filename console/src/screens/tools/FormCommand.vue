<script setup lang="ts">
// The command that makes the call a form holds. How a value is quoted, and what is never kept, is
// the server's to say, so it is made when it is copied, and stands until the form changes.
import { computed, shallowRef } from 'vue'
import { failureOf, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { tellFailure } from '../../notices'
import { visible } from '../../text'
import { copyCommand } from '../runs/again'
import type { Command } from '../runs/shapes'
import { postForm, type Problem } from '../search/form'

const props = defineProps<{
  level: string; operation: string; usage: string; typed: () => Record<string, unknown>; show: (found: Problem[]) => Promise<void>
  /** What is wrong with it that the server can't tell: it is said on its field, and nothing is copied. */
  wrong?: () => Problem[]
}>()
const made = shallowRef<{ of: string; command: string } | null>(null)
const now = computed(() => JSON.stringify(props.typed()))
const copying = shallowRef(false)
async function copy(): Promise<void> {
  if (copying.value) return
  const wrong = props.wrong?.() ?? []
  if (wrong.length) return props.show(wrong)
  copying.value = true
  const of = now.value
  try {
    const said = await postForm<Command | { problems: Problem[] }>(props.operation, inLevel(props.level, 'commands', props.operation, 'command'), { params: JSON.parse(of) })
    if ('problems' in said) return await props.show(said.problems)
    made.value = { of, command: said.command }
    await copyCommand(props.level, said)
  } catch (error) {
    tellFailure(failureOf(error))
  } finally {
    copying.value = false
  }
}
</script>

<template>
  <div class="command">
    <code class="grow">{{ visible(made?.of === now ? made.command : usage) }}</code>
    <KeyButton act="copyCall" small :unavailable="copying ? 'It is being copied' : null" @press="copy">Copy as command</KeyButton>
  </div>
</template>
