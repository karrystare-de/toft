<script setup lang="ts">
// The vault in Global: how many profiles each level has, and nothing that says where a system is.
import { get } from '../../api'
import { pageIn } from '../../levels'
import AcrossLevels from '../../shell/AcrossLevels.vue'
import { many } from '../lakes/words'
import { inVault } from './vault'

const count = async (level: string, signal: AbortSignal): Promise<string> =>
  many((await get<{ profiles: number }>(inVault(level, 'count'), {}, signal)).profiles, 'profile')
</script>

<template>
  <AcrossLevels title="Profiles belong to a level" :count="count" :to="(level) => pageIn(level, 'vault')">
    <p>
      Global shows how many profiles each level has, never their names, hosts or logins. Pick a level
      to see its vault.
    </p>
  </AcrossLevels>
</template>
