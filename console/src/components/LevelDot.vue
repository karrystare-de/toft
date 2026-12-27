<script setup lang="ts">
// Which level a thing in a row is of: the page's own by its sign, and personal's in a tenant by its sign,
// a lock and its name, as it can only be read there. `said`: the words beside it have that name. What is
// only read out ends with a space, as a name stands right after it.
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { levelNamed } from '../levels'
import LevelSquare from './LevelSquare.vue'
import ShapeIcon from './ShapeIcon.vue'

const props = defineProps<{ personal: boolean; said?: boolean }>()
const route = useRoute() // of its own side, of two pages side by side
const PERSONAL = { name: 'personal', colour: null }
const level = computed(() => String(route.params.level))
</script>

<template>
  <span v-if="props.personal && level !== 'personal'" class="lock" :class="{ whose: !said }" title="Personal: read-only in a tenant"><LevelSquare :of="PERSONAL" plain /><ShapeIcon shape="lock" /><span :class="{ hidden: said }">Personal</span><span class="hidden"> read-only here </span></span>
  <template v-else><LevelSquare :of="personal ? PERSONAL : levelNamed(level)" plain /><span class="hidden">{{ personal ? 'Personal ' : '' }}</span></template>
</template>
