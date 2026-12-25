<script setup lang="ts">
// Why an entry of the trash was not put back, under its row, and what can be done about it there: give
// it another name, or restore its scope first.
import { onMounted, ref, useTemplateRef } from 'vue'
import type { Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import type { Help } from './shapes'

const props = defineProps<{ why: Issue; help: Help; waits: string | null }>()
const emit = defineEmits<{ as: [name: string]; first: []; leave: [] }>()
const typed = ref(props.help.free ?? '')
const box = useTemplateRef('box')
const field = useTemplateRef('field')
const first = useTemplateRef('first')
const leave = useTemplateRef('leave')
const inBox = () => !!box.value?.contains(document.activeElement)
onMounted(() => {
  if (field.value) field.value.select()
  ;(field.value ?? first.value ?? leave.value)?.focus()
})
</script>

<template>
  <div ref="box" class="trash-asked">
    <ErrorBox :issue="why">
      <div class="row">
        <template v-if="help.scope_trash_id">
          <KeyButton ref="first" act="confirm" look="main" :key-when="inBox" :unavailable="waits" @press="emit('first')">Restore the scope first</KeyButton>
        </template>
        <template v-else-if="help.free">
          <label class="labelled grow">
            <span>Bring it back as</span>
            <input ref="field" v-model="typed" type="text" class="line mono grow" maxlength="255" spellcheck="false" autocomplete="one-time-code" form="nowhere">
          </label>
          <KeyButton act="confirm" look="main" :key-when="inBox" :unavailable="waits ?? (typed.trim() ? null : 'Type a name first')" @press="emit('as', typed.trim())">Restore as this</KeyButton>
        </template>
        <KeyButton ref="leave" act="cancel" @press="emit('leave')">Leave it in the trash</KeyButton>
      </div>
    </ErrorBox>
  </div>
</template>
