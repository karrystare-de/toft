<script setup lang="ts">
// Pick an artifact by part of its name, on the page itself: Enter takes it, Esc leaves things as
// they are.
import { shallowRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'
import ArtifactPicker from '../artifacts/ArtifactPicker.vue'

interface One { id: string; name: string; type: string; read_only: boolean }
defineProps<{
  level: string; making: string | null
  /** What its field, its button and that button before anything is picked say. */
  label: string; act: string; none: string
  /** Only of this type, only the level's own; or none of that type. */
  type?: string; own?: boolean; without?: string
}>()
const emit = defineEmits<{ pick: [one: One]; cancel: [] }>()
useOwnKeys()
const one = shallowRef<One | null>(null)
const pick = () => { if (one.value) emit('pick', one.value) }
</script>

<template>
  <div class="form-row">
    <ArtifactPicker v-model="one" :level="level" :label="label" :type="type" :own="own" :without="without" except="" />
    <KeyButton keys="Enter" look="main" :unavailable="one ? making : none" @press="pick">{{ act }}</KeyButton>
    <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
  </div>
</template>
