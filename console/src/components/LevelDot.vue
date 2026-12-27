<script setup lang="ts">
// Which level an artifact in a row is of, by its sign: the page's own, or personal's, which has a lock
// too where it is read-only. Its hidden words end with a space, as a name stands right after it.
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { levelNamed } from '../levels'
import LevelSquare from './LevelSquare.vue'
import ShapeIcon from './ShapeIcon.vue'

const props = defineProps<{ personal: boolean; readOnly?: boolean }>()
const route = useRoute() // of its own side, of two pages side by side
const of = computed(() => (props.personal ? { name: 'personal', colour: null } : levelNamed(String(route.params.level))))
</script>

<template>
  <LevelSquare :of="of" plain /><span class="hidden">{{ personal ? 'Personal ' : '' }}</span>
  <span v-if="readOnly" class="lock" title="Personal: read-only in a tenant"><ShapeIcon shape="lock" /><span class="hidden">read-only here </span></span>
</template>
