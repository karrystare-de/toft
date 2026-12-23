<script setup lang="ts">
// A new link from an artifact: its type, and where it goes.
import { ref, shallowRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'
import { visible } from '../../text'
import ArtifactPicker from './ArtifactPicker.vue'
import type { Artifact } from './shapes'

const props = defineProps<{ level: string; artifact: Pick<Artifact, 'id' | 'name'>; types: string[] }>()
const emit = defineEmits<{ add: [type: string, target: { id: string; name: string }]; cancel: [] }>()
useOwnKeys()
const type = ref('related_to')
const target = shallowRef<{ id: string; name: string; type: string; read_only: boolean } | null>(null)
const add = () => {
  if (target.value) emit('add', type.value, target.value)
}
</script>

<template>
  <div class="form-row">
    <span class="mono">{{ visible(artifact.name) }}</span>
    <select v-model="type" aria-label="Link type"><option v-for="one in props.types" :key="one">{{ one }}</option></select>
    <span aria-hidden="true">→</span>
    <ArtifactPicker v-model="target" :level="level" label="Link target" :except="artifact.id" />
    <KeyButton keys="Enter" look="main" :unavailable="target ? null : 'Pick what it links to'" @press="add">Add link</KeyButton>
    <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
  </div>
</template>
