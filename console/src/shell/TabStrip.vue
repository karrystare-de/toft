<script setup lang="ts">
// The pages that are open in this level, once there is more than one.
import { useRouter } from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import ShapeIcon from '../components/ShapeIcon.vue'
import { closeTab, current, goToTab, nextTab, shownTabs } from '../tabs'

const router = useRouter()
</script>

<template>
  <div v-if="shownTabs.length > 1" class="open-tabs" data-own-del role="group" aria-label="Open pages">
    <span v-for="tab in shownTabs" :key="tab.id" class="open-tab" :class="{ on: tab === current }">
      <KeyButton alike look="segment" :current="tab === current" @press="goToTab(router, tab)">
        <span class="open-tab-name">{{ tab.name }}</span>
      </KeyButton>
      <KeyButton
        v-bind="tab === current ? { act: 'closeTab' } : { alike: true }" look="icon" small
        :label="`Close ${tab.name}`" @press="closeTab(router, tab)"
      >
        <ShapeIcon shape="close" />
      </KeyButton>
    </span>
    <span class="row tight">
      <KeyButton act="tabBefore" look="icon" small label="The tab before" @press="nextTab(router, -1)"><ShapeIcon shape="back" /></KeyButton>
      <KeyButton act="nextTab" look="icon" small label="The next tab" @press="nextTab(router, 1)"><ShapeIcon shape="forward" /></KeyButton>
    </span>
  </div>
</template>
