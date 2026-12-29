<script setup lang="ts">
// One line to type, in the page's flow: Enter keeps it, Esc leaves things as they are, and what was typed is
// there when it is opened again (`forms.ts`).
import { computed, onMounted, watch } from 'vue'
import type { Failure } from '../../api'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { orWhy, useForm } from '../../forms'
import { useOwnKeys } from '../../keys'
import { tellFailure } from '../../notices'
import { visible } from '../../text'
import TagField from './TagField.vue'

const props = defineProps<{
  level: string
  /** Which line it is, and what it is about: `artifacts.tag`. */
  form: string; of?: string
  /** How a sentence calls it: `a tag`. */
  called: string
  label: string; does: string; maxlength?: number
  /** It is a tag of this level: those there are, but for the ones it `had`, are offered while it is typed. */
  tagOf?: string; had?: readonly string[]
  /** What it begins with. */
  begin?: string
  /** Whether it may stay empty. */
  optional?: boolean
  /** It is the title of one thing: what is typed while it is saved goes on in it. */
  typesOn?: boolean
  /** Does what it is for, and says so: whether it was done. The form goes then. `began`: what it said as its
   * reader began to type. `refused` is told why it was not done, which this says then, wherever its reader is. */
  save: (text: string, began: string, refused: (why: Failure) => void) => Promise<boolean>
}>()
const emit = defineEmits<{ cancel: [] }>()
useOwnKeys()
const form = useForm({ ...props, name: props.called, begins: () => ({ text: props.begin ?? '' }), close: () => { emit('cancel') } })
const { now } = form
watch(() => form.refused, (why) => { if (why) tellFailure(why) }, { immediate: true })
onMounted(() => { if (!form.isBack) form.toFirst() })
const cannot = computed(() => (form.going ? 'It is on its way' : now.text.trim() || props.optional ? null : 'Type it first'))
const save = () => {
  const [text, began] = [now.text.trim(), form.was.text]
  void form.send(orWhy((refused) => props.save(text, began, refused)), { what: text ? `“${visible(text)}”` : props.called, done: 'saved' })
}
</script>

<template>
  <span class="row tight" data-del="off">
    <TagField v-if="tagOf" v-model="now.text" :level="tagOf" :had="had" :label="label" :placeholder="label" :maxlength="maxlength" />
    <span v-else class="field short" :class="{ long: begin }">
      <input v-model="now.text" type="text" :aria-label="props.label" :placeholder="props.label" :maxlength="maxlength ?? 200" autocomplete="one-time-code" form="nowhere">
    </span>
    <KeyButton act="confirm" look="main" :unavailable="cannot" @press="save">{{ does }}</KeyButton>
    <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
    <KeptHere :form="form" :names="{ text: 'name' }" />
  </span>
</template>
