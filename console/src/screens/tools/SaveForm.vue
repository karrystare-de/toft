<script setup lang="ts">
// What a form holds as a preset. The server says first what is wrong with it, on its fields, and
// what the preset would ask for each time, so its dialog opens on a call that can be kept.
import { ref, shallowRef } from 'vue'
import { failureOf, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import { notActive } from '../../levels'
import { tellFailure } from '../../notices'
import { nameFor, saidSaved } from '../runs/again'
import SavePreset from '../runs/SavePreset.vue'
import type { Command, Saved } from '../runs/shapes'
import { about, type Field, postForm, type Problem } from '../search/form'

const props = defineProps<{ level: string; operation: string; fields: Field[]; typed: () => Record<string, unknown>; show: (found: Problem[]) => Promise<void> }>()
const emit = defineEmits<{ saved: [] }>()
const looking = ref(false)
const keeping = shallowRef<{ params: Record<string, unknown>; asks: string[]; called: string } | null>(null)
async function open(): Promise<void> {
  if (looking.value) return
  looking.value = true
  const params = props.typed()
  try {
    const said = await postForm<Command | { problems: Problem[] }>(props.operation, inLevel(props.level, 'commands', props.operation, 'command'), { params })
    if ('problems' in said) return await props.show(said.problems)
    const on = about(props.fields, params).on.replace(' on ', '')
    keeping.value = { params, asks: said.lacks, called: nameFor(props.operation, on || null) }
  } catch (error) {
    tellFailure(failureOf(error))
  } finally {
    looking.value = false
  }
}
const kept = ({ params, asks }: { params: Record<string, unknown>; asks: string[] }) =>
  Object.fromEntries(Object.entries(params).filter(([name]) => !asks.includes(name)))
function saved(preset: Saved): void {
  keeping.value = null
  saidSaved(props.level, preset)
  emit('saved')
}
</script>

<template>
  <KeyButton keys="Alt+S" :unavailable="notActive(level) ?? (looking ? 'It is being looked at' : null)" @press="open">Save as preset…</KeyButton>
  <SavePreset
    v-if="keeping" :level="level" title="Save as preset" :called="keeping.called" :operation="operation" :params="kept(keeping)" :asks="keeping.asks.map((field) => ({ field }))" :from="{ operation, params: keeping.params }"
    @saved="saved" @cancel="keeping = null"
  />
</template>
