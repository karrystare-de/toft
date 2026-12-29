<script setup lang="ts">
// Another title for a file, or the one it comes back under from the trash. One that is taken is
// refused here, with one that is free.
import { computed, onMounted, useId } from 'vue'
import type { Failure } from '../../api'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import { orWhy, useForm } from '../../forms'
import { useOwnKeys } from '../../keys'
import { visible } from '../../text'
import type { Taken } from './acts'

const props = defineProps<{
  level: string
  /** Which title it is, another one or the one that it comes back under, and of which file. */
  form: 'library.title' | 'library.restore'; of: string
  begin: string; does: string; making: string | null; taken: Taken | null
  /** Gives it the title, and says so: whether it was done. `anyway`: with one that was refused, as the documents
   * that show another file by it are to show this one. `refused` is told why it was not done. */
  save: (title: string, anyway: boolean | undefined, refused: (why: Failure) => void) => Promise<boolean>
}>()
const emit = defineEmits<{ cancel: []; typed: [] }>()
useOwnKeys()
const form = useForm({
  level: props.level, form: props.form, of: props.of, typesOn: true, name: `another title for “${visible(props.begin)}”`, begins: () => ({ title: props.begin }), close: () => { emit('cancel') },
})
const { now } = form
const id = useId()
onMounted(() => { if (!form.isBack) form.toFirst() })
const cannot = computed(() => (form.going ? 'It is on its way' : props.making ?? (now.title.trim() ? null : 'Type its title first')))
const save = (anyway?: boolean) => {
  const title = now.title.trim()
  void form.send(orWhy((refused) => props.save(title, anyway, refused)), { what: `“${visible(title)}”`, done: 'saved' })
}
function take(free: string): void {
  now.title = free
  emit('typed')
  form.toEnd()
}
</script>

<template>
  <div class="stack rename">
    <KeptHere :form="form" />
    <div class="row">
      <input :id="id" v-model="now.title" class="line grow" type="text" maxlength="200" aria-label="Title" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!taken || undefined" :aria-describedby="taken ? `${id}-why` : undefined" @input="emit('typed')">
      <KeyButton act="confirm" look="main" :unavailable="cannot" @press="save()">{{ does }}</KeyButton>
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
    </div>
    <div v-if="taken" :id="`${id}-why`" class="error small" role="alert">
      <span><SaidWords :text="taken.failure.message" /></span>
      <div class="fix">
        <b>How to fix:</b> <SaidWords :text="(!taken.free && taken.failure.hint) || 'give it another title.'" />
        <KeyButton v-if="taken.free" alike small @press="take(taken.free)">Use “{{ visible(taken.free) }}”</KeyButton>
        <KeyButton v-if="taken.anyway" alike small @press="save(true)">Have them show this one</KeyButton>
      </div>
    </div>
    <slot />
  </div>
</template>
