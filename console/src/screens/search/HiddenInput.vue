<script setup lang="ts">
// A secret, typed hidden. It is in the page's memory until the call starts or the page is left,
// and nowhere else. One of more than one line (a key file's text) is pasted whole: the browser's
// own hidden field would drop its line ends.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'

const props = defineProps<{ id: string; value: string; label: string; describedBy: string; invalid: boolean; placeholder?: string }>()
const emit = defineEmits<{ set: [text: string] }>()
/** By `v-model`, which gives the field its text alone: a bound `value` is an attribute too, and
 * would be in the page's HTML, which a browser can save to a file. */
const text = computed({ get: () => props.value, set: (now) => emit('set', now) })
const lines = computed(() => props.value.split('\n').length)
function pasted(event: ClipboardEvent): void {
  const text = event.clipboardData?.getData('text') ?? ''
  if (!/[\r\n]/.test(text.trimEnd())) return
  event.preventDefault()
  emit('set', text.replace(/\r\n?/g, '\n'))
}
</script>

<template>
  <span v-if="lines > 1" class="row tight">
    <span class="pill is-quiet">{{ lines }} lines pasted, hidden</span>
    <KeyButton alike small :label="`Clear ${label}`" @press="emit('set', '')">Clear</KeyButton>
  </span>
  <input
    v-else :id="id" v-model="text" type="password" autocomplete="new-password" spellcheck="false" :aria-label="label" :placeholder="placeholder"
    :aria-describedby="describedBy" :aria-invalid="invalid" @paste="pasted"
  >
</template>
