<script setup lang="ts">
// Asks before a production profile is tested, and says what a test does.
import { computed } from 'vue'
import ConfirmBox from '../../components/ConfirmBox.vue'
import { visible } from '../../text'
import type { Profile } from './shapes'
import { isProd, whereOf, whoOf } from './words'

/** `asks`: what the server says the test uses. */
const props = defineProps<{ one: Profile; asks: string[] }>()
const emit = defineEmits<{ keep: []; act: [] }>()
const where = computed(() => {
  const [place, who] = [whereOf(props.one), whoOf(props.one)]
  const at = place ? `connects to ${place}` : 'connects to its system'
  return visible(who ? `${at} as ${who}` : at)
})
</script>

<template>
  <ConfirmBox over title="Test the production profile?" keep="Don’t test" does="Test in production" @keep="emit('keep')" @act="emit('act')">
    <p class="vault-bar"><b>PRODUCTION</b> <span class="mono">{{ visible(one.name) }}</span></p>
    <p v-if="!isProd(one)">{{ visible(asks.join(' ')) }}</p>
    <p>toft {{ where }} and runs one trivial call. It reads no row and changes nothing.</p>
    <p>This call runs in a session of its own, opened in production. The rest of the console stays where it is.</p>
  </ConfirmBox>
</template>
