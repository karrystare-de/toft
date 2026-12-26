<script setup lang="ts">
// "Make a task" on the page of a thing: quick capture opens for a task about it. What is captured over
// the page by its own key is about it too.
import { type About, useAbout } from '../../about'
import KeyButton from '../../components/KeyButton.vue'
import { notActive } from '../../levels'
import { makeTask } from './capturing'

const props = defineProps<{
  level: string
  about: About
  /** What the task says to begin with. */
  text?: string
  /** The page has its key for something else: Tab leads here. */
  keyless?: boolean
  /** What goes before: a menu that it is in closes. */
  before?: () => Promise<void>
}>()
useAbout(() => props.about)
async function press(): Promise<void> {
  const { level, about, text } = props
  await props.before?.()
  await makeTask(level, about, text)
}
</script>

<template>
  <KeyButton v-if="keyless" alike :unavailable="notActive(level)" @press="press">Make a task…</KeyButton>
  <KeyButton v-else act="makeTask" :unavailable="notActive(level)" @press="press">Make a task…</KeyButton>
</template>
