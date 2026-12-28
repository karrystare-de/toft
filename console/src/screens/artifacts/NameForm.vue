<script setup lang="ts">
// One line to type, in the page's flow: Enter keeps it, Esc leaves things as they are.
import { onMounted, ref, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'
import TagField from './TagField.vue'

const props = defineProps<{
  label: string; does: string; maxlength?: number
  /** It is a tag of this level: those there are, but for the ones it `had`, are offered while it is typed. */
  tagOf?: string; had?: readonly string[]
  /** What it begins with. */
  begin?: string
  /** Whether it may stay empty. */
  optional?: boolean
}>()
const emit = defineEmits<{ save: [text: string]; cancel: [] }>()
useOwnKeys()
const text = ref(props.begin ?? '')
const [box, tag] = [useTemplateRef('box'), useTemplateRef('tag')]
onMounted(() => { (box.value ?? tag.value)?.focus(); box.value?.select() })
const save = () => {
  if (text.value.trim() || props.optional) emit('save', text.value.trim())
}
</script>

<template>
  <span class="row tight">
    <TagField v-if="tagOf" ref="tag" v-model="text" :level="tagOf" :had="had" :label="label" :placeholder="label" :maxlength="maxlength" />
    <span v-else class="field short" :class="{ long: begin }">
      <input ref="box" v-model="text" type="text" :aria-label="props.label" :placeholder="props.label" :maxlength="maxlength ?? 200" autocomplete="one-time-code" form="nowhere">
    </span>
    <KeyButton act="confirm" look="main" :unavailable="text.trim() || optional ? null : 'Type it first'" @press="save">{{ does }}</KeyButton>
    <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
  </span>
</template>
