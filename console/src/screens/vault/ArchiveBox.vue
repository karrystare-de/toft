<script setup lang="ts">
// Asks before a profile is archived: its secret goes with it, and nothing brings it back. What
// names it, and will fail without it, is said here.
import { computed } from 'vue'
import type { Issue } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import WarningList from '../../components/WarningList.vue'
import { visible } from '../../text'
import { KEYS } from './keys'
import type { Naming, Profile } from './shapes'
import { isProd, namedSaid, things } from './words'

/** `untold`: what could not be read, and so may name it too. */
const props = defineProps<{ one: Profile; level: string; named: Naming[]; total: number; untold: Issue[] }>()
const emit = defineEmits<{ keep: []; act: [] }>()
const secret = computed(() => props.one.secret === 'set' || props.one.secret === 'gone')
const names = computed(() => {
  const said = props.total
    ? `${things(props.total)} in ${props.level} ${props.total === 1 ? 'names' : 'name'} it and will fail: ${namedSaid(props.named.map(({ name }) => name), props.total)}.`
    : props.untold.length ? '' : `Nothing saved in ${props.level} names it.`
  return [said, props.untold.length ? `Not everything saved in ${props.level} could be read, so something may name it that is not told here:` : ''].filter(Boolean).join(' ')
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
    <WarningList :warnings="untold" />
  </ConfirmBox>
</template>
