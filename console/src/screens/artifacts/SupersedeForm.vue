<script setup lang="ts">
// The artifact that takes the place of this one: another of its type and level.
import { shallowRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'
import { visible } from '../../text'
import ArtifactPicker from './ArtifactPicker.vue'
import type { Artifact } from './shapes'

defineProps<{ level: string; artifact: Artifact }>()
const emit = defineEmits<{ pick: [by: { id: string; name: string }]; cancel: [] }>()
useOwnKeys()
const by = shallowRef<{ id: string; name: string; type: string; read_only: boolean } | null>(null)
const pick = () => {
  if (by.value) emit('pick', by.value)
}
</script>

<template>
  <div class="form-row">
    <span>{{ visible(artifact.name) }} is superseded by another {{ visible(artifact.type) }}:</span>
    <ArtifactPicker v-model="by" :level="level" label="What supersedes it" :type="artifact.type" own :except="artifact.id" />
    <KeyButton keys="Enter" look="main" :unavailable="by ? null : 'Pick what supersedes it'" @press="pick">Supersede</KeyButton>
    <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
  </div>
</template>
