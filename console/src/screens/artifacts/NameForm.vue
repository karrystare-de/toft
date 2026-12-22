<script setup lang="ts">
// One line to type, in the page's flow: Enter keeps it, Esc leaves things as they are.
import { onMounted, ref, useId, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'
import { visible } from '../../text'

const props = defineProps<{ label: string; act: string; suggestions?: string[]; maxlength?: number }>()
const emit = defineEmits<{ save: [text: string]; cancel: [] }>()
useOwnKeys()
const text = ref('')
const box = useTemplateRef('box')
const list = useId()
onMounted(() => box.value?.focus())
const save = () => {
  if (text.value.trim()) emit('save', text.value.trim())
}
</script>

<template>
  <span class="row tight">
    <span class="field short">
      <input ref="box" v-model="text" type="text" :aria-label="props.label" :placeholder="props.label" :maxlength="maxlength ?? 200" autocomplete="off" :list="suggestions ? list : undefined">
    </span>
    <datalist v-if="suggestions" :id="list"><option v-for="one in suggestions" :key="one" :value="visible(one)" /></datalist>
    <KeyButton keys="Enter" look="main" :unavailable="text.trim() ? null : 'Type it first'" @press="save">{{ act }}</KeyButton>
    <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
  </span>
</template>
