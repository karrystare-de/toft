<script setup lang="ts">
// SQL to read and to edit: a plain field over its own lines, coloured and numbered. The keyboard,
// the browser's undo and a screen reader have a textarea; the lines under it are for the eye.
import { computed, useTemplateRef } from 'vue'
import { linesOf } from '../sql'

defineProps<{ label: string; describedBy?: string; readOnly?: boolean }>()
const text = defineModel<string>({ required: true })
const lines = computed(() => linesOf(text.value))
const field = useTemplateRef('field')
defineExpose({ focus: () => field.value?.focus() })
</script>

<template>
  <div class="sql" :class="{ 'is-fixed': readOnly }">
    <div class="sql-numbers" aria-hidden="true"><div v-for="(_, at) in lines" :key="at">{{ at + 1 }}</div></div>
    <div class="sql-lines">
      <pre aria-hidden="true"><template v-for="(line, at) in lines" :key="at"><span v-for="(piece, place) in line" :key="place" :class="piece.kind && `sql-${piece.kind}`">{{ piece.text }}</span>{{ '\n' }}</template></pre>
      <textarea
        ref="field" v-model="text" :readonly="readOnly" :aria-label="label" :aria-describedby="describedBy" wrap="off"
        spellcheck="false" autocomplete="off" autocorrect="off" autocapitalize="off"
      />
    </div>
  </div>
</template>
