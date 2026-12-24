<script setup lang="ts">
// Asks before a profile is archived: its secret goes with it, and nothing brings it back. What
// names it, and will fail without it, is said here.
import { computed } from 'vue'
import ConfirmBox from '../../components/ConfirmBox.vue'
import { visible } from '../../text'
import { KEYS } from './keys'
import type { Naming, Profile } from './shapes'
import { isProd, namedSaid, things } from './words'

/** `untold`: why it is not known of some whether they name it. */
const props = defineProps<{ one: Profile; level: string; named: Naming[]; total: number; untold: boolean }>()
const emit = defineEmits<{ keep: []; act: [] }>()
const secret = computed(() => props.one.secret === 'set' || props.one.secret === 'gone')
const names = computed(() => {
  if (!props.total) return props.untold ? `Not everything in ${props.level} could be asked whether it names this profile.` : `Nothing saved in ${props.level} names it.`
  const said = `${things(props.total)} in ${props.level} ${props.total === 1 ? 'names' : 'name'} it and will fail: ${namedSaid(props.named.map(({ name }) => name), props.total)}.`
  return props.untold ? `${said} Not everything could be asked.` : said
})
</script>

<template>
  <ConfirmBox over danger :title="`Archive ${visible(one.name)}?`" keep="Keep it" :act="isProd(one) ? 'Archive the production profile' : 'Archive it'" :act-keys="KEYS.yes" @keep="emit('keep')" @act="emit('act')">
    <p v-if="isProd(one)" class="vault-bar"><b>PRODUCTION</b> <span class="mono">{{ visible(one.name) }}</span></p>
    <p>
      No call can use the profile any more{{ secret ? ', and its secret is deleted from the OS keyring' : '' }}.
      This can’t be undone: to use it again you add it again{{ secret ? ', secret included' : '' }}.
    </p>
    <p>{{ names }}</p>
  </ConfirmBox>
</template>
