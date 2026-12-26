<script setup lang="ts">
// Asks before a query that a pipeline runs is no longer active (`useUnlessUsed`).
import ConfirmBox from '../../components/ConfirmBox.vue'
import { visible } from '../../text'
import type { AskedFirst } from './uses'

const asking = defineModel<AskedFirst | null>({ required: true })
function goOn(): void {
  const asked = asking.value
  asking.value = null
  void asked?.go()
}
</script>

<template>
  <ConfirmBox v-if="asking" over :title="`${asking.does}: ${visible(asking.of)}?`" keep="Keep it active" :does="asking.does" @keep="asking = null" @act="goOn">
    <span>{{ visible(asking.said) }} A pipeline that runs it fails until the query is active again.</span>
  </ConfirmBox>
</template>
