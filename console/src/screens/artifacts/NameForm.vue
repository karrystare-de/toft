<script setup lang="ts">
// One line to type, in the page's flow: Enter keeps it, Esc leaves things as they are.
import { onMounted, ref, useId, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import NameOptions from '../../components/NameOptions.vue'
import { useOwnKeys } from '../../keys'

const props = defineProps<{
  label: string; does: string; suggestions?: string[]; maxlength?: number
  /** What it begins with. */
  begin?: string
  /** Whether it may stay empty. */
  optional?: boolean
}>()
const emit = defineEmits<{ save: [text: string]; cancel: [] }>()
useOwnKeys()
const text = ref(props.begin ?? '')
const box = useTemplateRef('box')
const list = useId()
onMounted(() => { box.value?.focus(); box.value?.select() })
const save = () => {
  if (text.value.trim() || props.optional) emit('save', text.value.trim())
}
</script>

<template>
  <span class="row tight">
    <span class="field short" :class="{ long: begin }">
      <input ref="box" v-model="text" type="text" :aria-label="props.label" :placeholder="props.label" :maxlength="maxlength ?? 200" autocomplete="one-time-code" form="nowhere" :list="suggestions ? list : undefined">
    </span>
    <NameOptions v-if="suggestions" :id="list" :names="suggestions" />
    <KeyButton act="confirm" look="main" :unavailable="text.trim() || optional ? null : 'Type it first'" @press="save">{{ does }}</KeyButton>
    <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
  </span>
</template>
