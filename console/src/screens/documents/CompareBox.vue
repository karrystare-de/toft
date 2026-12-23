<script setup lang="ts">
// Two versions of a document side by side, and the way back to the older one.
import FormBox from '../../components/FormBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import DiffView from './DiffView.vue'

defineProps<{
  level: string; id: string; a: number; b: number; title: string
  /** Why the older one can't be brought back here; undefined when that is not what is asked. */
  fixed?: string | null
  restores?: boolean
}>()
const emit = defineEmits<{ close: []; restore: [] }>()
</script>

<template>
  <FormBox :title="title" @cancel="emit('close')">
    <DiffView :id="id" :level="level" :a="a" :b="b" />
    <div class="row">
      <span class="muted small grow">{{ restores ? 'Both versions stay in the history. Restoring makes a new version.' : 'Both versions stay in the history.' }}</span>
      <KeyButton keys="Escape" @press="emit('close')">Close</KeyButton>
      <KeyButton v-if="restores" keys="Alt+R" :unavailable="fixed" @press="emit('restore')">Restore the older one</KeyButton>
    </div>
  </FormBox>
</template>
