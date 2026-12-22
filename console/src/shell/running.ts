import { ref } from 'vue'

/** How many runs are running in the level: null before it says, and in Global. `RunningNow`
 * asks, and the navigation shows it too. */
export const running = ref<number | null>(null)
