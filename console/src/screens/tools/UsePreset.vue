<script setup lang="ts">
// One of personal's presets as one of the tenant's own, to run there: `SavePreset` over the page,
// with what it keeps.
import { onMounted, shallowRef } from 'vue'
import { failureOf, get, inLevel } from '../../api'
import { labelOf } from '../../levels'
import { tellFailure } from '../../notices'
import { visible } from '../../text'
import { saidSaved } from '../runs/again'
import SavePreset from '../runs/SavePreset.vue'
import type { Preset, Saved } from '../runs/shapes'

const props = defineProps<{ level: string; name: string }>()
/** `saved`: there is one more. `done`: the box can go, whether there is one or not. */
const emit = defineEmits<{ saved: []; done: [] }>()
const preset = shallowRef<Preset | null>(null)
onMounted(async () => {
  try {
    preset.value = await get<Preset>(inLevel(props.level, 'presets', props.name))
  } catch (error) {
    tellFailure(failureOf(error))
    emit('done')
  }
})
function saved(one: Saved): void {
  saidSaved(props.level, one)
  emit('saved')
  emit('done')
}
</script>

<template>
  <SavePreset
    v-if="preset" :level="level" :title="`Copy into ${visible(labelOf(level))}`" :called="name.replace(/^personal:/, '')" :operation="preset.operation ?? ''" :params="preset.params" :asks="preset.asks_for ?? []" :from="{ of: name }" :described="preset.description"
    @saved="saved" @cancel="emit('done')"
  />
</template>
