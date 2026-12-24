<script setup lang="ts">
// Which initiatives a thing belongs to, on its own page: put it in one, in place of the one it was
// in, or take it out. One operation says and does it, whatever the thing is, and one that waits in
// the inbox is sorted by it (`work.initiative_link`).
import { nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import type { useChanges } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { focusIfLost } from '../../focus'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import { type In, type Linked, nameOf, saidOfLink, saidOfUnlink } from './initiatives'
import PickOne from './PickOne.vue'

const props = defineProps<{
  level: string; id: string; fixed: string | null; making: string | null
  /** What its page holds of the thing: this is asked again whenever the page is. */
  page: unknown
  change: ReturnType<typeof useChanges>['change']
}>()
const its = shallowRef<In[] | null>(null)
useKept('its initiatives', its)
usePoll<{ initiatives: In[] }>({
  ask: (signal) => get(inLevel(props.level, 'initiatives', 'of', props.id), {}, signal),
  got: (answer) => { its.value = answer.initiatives },
  every: () => null,
  key: () => props.page,
})

const picking = ref(false)
const button = useTemplateRef('button')
const box = useTemplateRef('box')
async function close(): Promise<void> {
  picking.value = false
  await nextTick()
  button.value?.focus()
}
async function put(one: { id: string }): Promise<void> {
  if (await props.change<Linked>(['initiatives', one.id, 'link'], { things: [props.id], instead: true }, saidOfLink)) await close()
}
async function takeOut(one: In): Promise<void> {
  await props.change<Linked>(['initiatives', one.id, 'unlink'], { things: [props.id] }, saidOfUnlink)
  await nextTick()
  focusIfLost(box.value) // the button is gone with its line
}
</script>

<template>
  <div ref="box" class="stack part" tabindex="-1" role="group" aria-label="Initiative">
    <span class="choices-name bare">Initiative</span>
    <div v-for="one in its ?? []" :key="one.id" class="belongs">
      <RouterLink class="grow" :to="pageIn(level, 'initiatives', one.id)">{{ nameOf(one) }}</RouterLink>
      <KeyButton v-if="!fixed && !one.id.startsWith('personal:')" alike look="bare" :label="`Take it out of ${nameOf(one)}`" :unavailable="making" @press="takeOut(one)">×</KeyButton>
    </div>
    <span v-if="its && !its.length && !picking" class="muted">none</span>
    <PickOne v-if="picking" :level="level" :making="making" label="Part of its name" act="Put it in" none="Pick an initiative" type="initiative" own @pick="put" @cancel="close" />
    <div v-else-if="its && !fixed"><KeyButton ref="button" keys="Alt+P" small @press="picking = true">{{ its.length ? 'Another one…' : 'Put it in one…' }}</KeyButton></div>
  </div>
</template>
