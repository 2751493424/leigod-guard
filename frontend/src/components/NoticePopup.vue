<script setup lang="ts">
import { computed } from 'vue'
import type { Component } from 'vue'
import {
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from 'reka-ui'
import { CircleAlertIcon, CircleCheckIcon, InfoIcon } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { closeNotice, noticeState } from '@/lib/notice'

const open = computed(() => !!noticeState.current)

const kind = computed(() => noticeState.current?.kind ?? 'info')

const icon = computed<Component>(() => {
  if (kind.value === 'success') return CircleCheckIcon
  if (kind.value === 'error') return CircleAlertIcon
  return InfoIcon
})

const tone = computed(() =>
  kind.value === 'success'
    ? 'bg-success/12 text-success ring-success/25'
    : kind.value === 'error'
      ? 'bg-destructive/12 text-destructive ring-destructive/25'
      : 'bg-primary/12 text-primary ring-primary/25',
)

function handleOpen(value: boolean) {
  if (!value) closeNotice()
}
</script>

<template>
  <DialogRoot :open="open" @update:open="handleOpen">
    <DialogPortal>
      <DialogOverlay
        class="data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 fixed inset-0 z-50 bg-black/60 backdrop-blur-[2px]"
      />
      <DialogContent
        class="bg-card text-card-foreground data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95 fixed top-1/2 left-1/2 z-50 w-[min(27rem,92vw)] -translate-x-1/2 -translate-y-1/2 rounded-2xl border p-6 shadow-2xl duration-150 outline-none"
      >
        <div class="flex items-start gap-4">
          <div
            :class="cn(
              'flex size-11 shrink-0 items-center justify-center rounded-full ring-1',
              tone,
            )"
          >
            <component :is="icon" class="size-5" />
          </div>
          <div class="min-w-0 flex-1 pt-1">
            <DialogTitle class="text-base leading-snug font-semibold tracking-tight">
              {{ noticeState.current?.title }}
            </DialogTitle>
            <DialogDescription
              v-if="noticeState.current?.description"
              class="text-muted-foreground mt-1.5 max-h-52 overflow-y-auto text-sm leading-relaxed break-words whitespace-pre-wrap"
            >
              {{ noticeState.current?.description }}
            </DialogDescription>
          </div>
        </div>

        <div class="mt-5 flex items-center justify-end">
          <Button
            :variant="kind === 'error' ? 'default' : 'secondary'"
            size="sm"
            class="min-w-20"
            @click="closeNotice"
          >
            {{ kind === 'error' ? '知道了' : '好的' }}
          </Button>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
