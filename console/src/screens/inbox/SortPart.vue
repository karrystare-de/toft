<script setup lang="ts">
// One thing that a capture is filed with: the initiative it belongs to, or what it is linked to. The one
// that is picked shows, and that is what is filed. A name that is typed while none is picked is told
// (`typed`), so that nothing is filed without it unsaid.
import { nextTick, ref, useTemplateRef, watch } from 'vue'
import type { Act } from '../../acts'
import KeyButton from '../../components/KeyButton.vue'
import OwnKeys from '../../components/OwnKeys.vue'
import { visible } from '../../text'
import ArtifactPicker from '../artifacts/ArtifactPicker.vue'
import type { Named } from './sorting'

const props = defineProps<{
  level: string
  /** The capture that it is of, or that several are ticked: another one begins with its field closed. */
  of: string
  name: string
  /** What its field, its button, and the press that takes one away say. */
  label: string; opens: string; leaves: string; act: Act
  /** Only of this type, and only the level's own; never the one with this id. */
  type?: string; own?: boolean; except?: string
  fixed: string | null
}>()
const picked = defineModel<Named | null>({ required: true })
const typed = defineModel<string>('typed', { required: true })

const picking = ref(false)
const button = useTemplateRef('button')
watch(() => props.of, shut)
function shut(): void {
  picking.value = false
  typed.value = ''
}
async function close(): Promise<void> {
  shut()
  await nextTick()
  button.value?.focus()
}
function put(one: Named | null): Promise<void> {
  picked.value = one && { id: one.id, name: one.name }
  return close()
}
</script>

<template>
  <div class="stack part" role="group" :aria-label="name">
    <span class="choices-name bare">{{ name }}</span>
    <div v-if="picked" class="belongs">
      <span class="grow">{{ visible(picked.name) }}</span>
      <KeyButton alike look="bare" :label="`${leaves} ${visible(picked.name)}`" @press="put(null)">×</KeyButton>
    </div>
    <OwnKeys v-if="picking"><div class="form-row">
      <ArtifactPicker :model-value="null" :level="level" :label="label" :type="type" :own="own" :except="except ?? ''" @typed="typed = $event" @update:model-value="$event && put($event)" />
      <KeyButton act="cancel" @press="close">Cancel</KeyButton>
    </div></OwnKeys>
    <div v-else><KeyButton ref="button" :act="act" small :unavailable="fixed" @press="picking = true">{{ opens }}</KeyButton></div>
  </div>
</template>
