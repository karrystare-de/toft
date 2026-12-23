<script setup lang="ts">
// What a scope is, in pills: its kind, its status and its classification.
import { UNSET } from './scopes'
import type { ScopeLine } from './shapes'

defineProps<{ scope: Pick<ScopeLine, 'kind' | 'status' | 'classification'>; only?: 'classification' }>()
</script>

<template>
  <template v-if="!only"><span class="pill is-quiet">{{ scope.kind }}</span><span class="pill is-quiet">{{ scope.status }}</span></template>
  <span v-if="scope.classification" class="pill" :class="`class-${scope.classification}`">{{ scope.classification }}</span>
  <span v-else class="muted" title="Nobody classified it: toft storage mark --classification">{{ UNSET }}</span>
</template>
