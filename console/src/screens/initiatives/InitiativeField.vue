<script setup lang="ts">
// Which initiatives a thing belongs to, on its own page: put it in one, in place of those it was in
// or beside them, or take it out. One operation says and does it, whatever the thing is, and one
// that waits in the inbox is sorted by it (`work.initiative_link`).
import { computed, nextTick, ref, shallowRef, useTemplateRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import type { useChanges } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import { followLost } from '../../focus'
import { pageIn } from '../../levels'
import { usePoll } from '../../poll'
import { useKept } from '../../visits'
import { type In, type Linked, listed, nameOf, saidOfLink, saidOfUnlink } from './initiatives'
import PickOne from './PickOne.vue'

const props = withDefaults(defineProps<{
  level: string; id: string; fixed: string | null; making: string | null
  /** What its page holds of the thing: this is asked again whenever the page is. */
  page: unknown
  change: ReturnType<typeof useChanges>['change']
  /** Its button's, where something else on the page has `Alt+P`. */
  keys?: string
}>(), { keys: 'Alt+P' })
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
const picked = shallowRef<{ id: string; name: string; type: string; read_only: boolean } | null>(null)
watch(picking, () => { picked.value = null })
/** Those it would leave for the one that is picked: a tenant takes nothing out of Personal's. */
const others = computed(() => (its.value ?? []).filter(({ id }) => id !== picked.value?.id && !id.startsWith('personal:')))
const already = computed(() => ((its.value ?? []).some(({ id }) => id === picked.value?.id) ? 'It belongs to it already' : null))
async function put(one: { id: string }, instead: boolean): Promise<void> {
  if (await props.change<Linked>(['initiatives', one.id, 'link'], { things: [props.id], instead }, saidOfLink)) await close()
}
const takeOut = (one: In) => props.change<Linked>(['initiatives', one.id, 'unlink'], { things: [props.id] }, saidOfUnlink)
followLost(its, () => box.value) // the button goes with its line
</script>

<template>
  <div ref="box" class="stack part" tabindex="-1" role="group" aria-label="Initiative">
    <span class="choices-name bare">Initiative</span>
    <div v-for="one in its ?? []" :key="one.id" class="belongs">
      <RouterLink class="grow" :to="pageIn(level, 'initiatives', one.id)">{{ nameOf(one) }}</RouterLink>
      <KeyButton v-if="!fixed && !one.id.startsWith('personal:')" alike look="bare" :label="`Take it out of ${nameOf(one)}`" :unavailable="making" @press="takeOut(one)">×</KeyButton>
    </div>
    <span v-if="its && !its.length && !picking" class="muted">none</span>
    <PickOne
      v-if="picking" v-model="picked" :level="level" :making="making" label="Part of its name" none="Pick an initiative" type="initiative" own
      :act="others.length ? `In place of ${listed(others.map(nameOf))}` : 'Put it in'" :not="others.length ? null : already"
      :other="others.length ? `Beside ${others.length > 1 ? 'them' : 'it'}` : undefined" :not-other="already"
      @pick="put($event, true)" @other="put($event, false)" @cancel="close"
    />
    <div v-else-if="its && !fixed"><KeyButton ref="button" :keys="keys" small @press="picking = true">{{ its.length ? 'Another one…' : 'Put it in one…' }}</KeyButton></div>
  </div>
</template>
