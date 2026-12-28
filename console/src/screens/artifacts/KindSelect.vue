<script setup lang="ts">
// The kinds that many documents can be given at once. A log and a week's review are of their day, which toft
// makes; and each design starts a checklist of its own.
import { computed, useTemplateRef } from 'vue'
import { visible } from '../../text'
import { useDocumentWords } from '../documents/words'

const props = defineProps<{ level: string }>()
const kind = defineModel<string>({ required: true })
const words = useDocumentWords(props.level)
const kinds = computed(() => words.value.kinds.filter(({ name, dated }) => !dated && name !== 'design'))
const box = useTemplateRef('box')
defineExpose({ focus: () => box.value?.focus() })
</script>

<template>
  <select ref="box" v-model="kind" class="line" aria-label="The kind for all of them">
    <option value="" disabled>Pick a kind</option>
    <option v-for="{ name } in kinds" :key="name" :value="name">{{ visible(name) }}</option>
  </select>
</template>
