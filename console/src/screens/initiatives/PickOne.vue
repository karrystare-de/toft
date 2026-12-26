<script setup lang="ts">
// Pick an artifact by part of its name, on the page itself: Enter takes it, Esc leaves things as
// they are. It may be taken in a second way (`other`), with a button and a key of its own.
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'
import ArtifactPicker from '../artifacts/ArtifactPicker.vue'

interface One { id: string; name: string; type: string; read_only: boolean }
defineProps<{
  level: string; making: string | null
  /** What its field, its button and that button before anything is picked say; and the other one. */
  label: string; does: string; none: string; other?: string
  /** Why the one that is picked can't be taken, in the first way and in the other. */
  not?: string | null; notOther?: string | null
  /** Only of this type, only the level's own; or none of that type, and not the one with this id. */
  type?: string; own?: boolean; without?: string; except?: string
}>()
const emit = defineEmits<{ pick: [one: One]; other: [one: One]; cancel: [] }>()
useOwnKeys()
const one = defineModel<One | null>({ default: null })
</script>

<template>
  <div class="form-row">
    <ArtifactPicker v-model="one" :level="level" :label="label" :type="type" :own="own" :without="without" :except="except ?? ''" />
    <KeyButton act="confirm" look="main" class="wraps" :unavailable="one ? making ?? not : none" @press="one && emit('pick', one)">{{ does }}</KeyButton>
    <KeyButton v-if="other" act="besideIt" :unavailable="one ? making ?? notOther : none" @press="one && emit('other', one)">{{ other }}</KeyButton>
    <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
  </div>
</template>
