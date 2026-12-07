<script setup lang="ts">
/**
 * 游戏图标：优先用后端从 exe 提取的 256×256 图标，取不到或加载失败就退回首字母色块。
 * 只要求 name + icon，扫描结果（还没有 id/启用状态）也能直接复用。
 */
import { computed, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    game: { name: string; icon?: string }
    sizeClass?: string
    roundedClass?: string
    fallbackTextClass?: string
  }>(),
  {
    sizeClass: 'size-9',
    roundedClass: 'rounded-xl',
    fallbackTextClass: 'text-sm',
  },
)

const failed = ref(false)

// 图标是后台异步生成的，地址从空变成有值时要给加载失败状态一次重来的机会
watch(
  () => props.game.icon,
  () => {
    failed.value = false
  },
)

const showImage = computed(() => !!props.game.icon && !failed.value)
</script>

<template>
  <img
    v-if="showImage"
    :src="game.icon"
    :alt="game.name"
    :class="[sizeClass, roundedClass, 'shrink-0 object-contain']"
    loading="lazy"
    draggable="false"
    @error="failed = true"
  />
  <div
    v-else
    :class="[
      sizeClass,
      roundedClass,
      fallbackTextClass,
      'bg-primary/15 text-primary flex shrink-0 items-center justify-center font-semibold',
    ]"
  >
    {{ game.name.slice(0, 1).toUpperCase() }}
  </div>
</template>
