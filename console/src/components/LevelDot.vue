<script setup lang="ts">
// Which level an artifact is of: personal's has its own colour in a tenant, and a lock where it
// is read-only.
import ShapeIcon from './ShapeIcon.vue'

defineProps<{ personal: boolean; readOnly?: boolean }>()
</script>

<template>
  <span class="level-dot" :class="{ personal }"><span class="hidden">{{ personal ? 'Personal' : '' }}</span></span>
  <span v-if="readOnly" class="lock" title="Personal: read-only in a tenant"><ShapeIcon shape="lock" /><span class="hidden">read-only here</span></span>
</template>
