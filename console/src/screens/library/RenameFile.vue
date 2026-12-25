<script setup lang="ts">
// Another title for a file, or the one it comes back under from the trash. One that is taken is
// refused here, with one that is free.
import { computed, onMounted, ref, useId, useTemplateRef } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import { useOwnKeys } from '../../keys'
import { visible } from '../../text'
import type { Taken } from './acts'

const props = defineProps<{ begin: string; does: string; making: string | null; taken: Taken | null }>()
/** `anyway`: with the title that was refused, as the documents that show another file by it are to
 * show this one. */
const emit = defineEmits<{ save: [title: string]; anyway: [title: string]; cancel: []; typed: [] }>()
useOwnKeys()
const text = ref(props.begin)
const box = useTemplateRef('box')
const id = useId()
onMounted(() => { box.value?.focus(); box.value?.select() })
const cannot = computed(() => props.making ?? (text.value.trim() ? null : 'Type its title first'))
function take(free: string): void {
  text.value = free
  emit('typed')
  box.value?.focus()
}
</script>

<template>
  <div class="stack rename">
    <div class="row">
      <input :id="id" ref="box" v-model="text" class="line grow" type="text" maxlength="200" aria-label="Title" autocomplete="one-time-code" form="nowhere" :aria-invalid="!!taken || undefined" :aria-describedby="taken ? `${id}-why` : undefined" @input="emit('typed')">
      <KeyButton act="confirm" look="main" :unavailable="cannot" @press="emit('save', text.trim())">{{ does }}</KeyButton>
      <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
    </div>
    <div v-if="taken" :id="`${id}-why`" class="error small" role="alert">
      <span><SaidWords :text="taken.failure.message" /></span>
      <div class="fix">
        <b>How to fix:</b> {{ taken.free ? 'give it another title.' : visible(taken.failure.hint ?? 'give it another title.') }}
        <KeyButton v-if="taken.free" alike small @press="take(taken.free)">Use “{{ visible(taken.free) }}”</KeyButton>
        <KeyButton v-if="taken.anyway" alike small @press="emit('anyway', text.trim())">Have them show this one</KeyButton>
      </div>
    </div>
    <slot />
  </div>
</template>
