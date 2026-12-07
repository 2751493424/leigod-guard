<script setup lang="ts">
import { computed } from 'vue'
import {
  DialogContent,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from 'reka-ui'
import { CircleHelpIcon, TriangleAlertIcon } from '@lucide/vue'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { confirmState, resolveConfirm } from '@/lib/confirm'

const open = computed(() => confirmState.open)

const icon = computed(() => (confirmState.danger ? TriangleAlertIcon : CircleHelpIcon))

const tone = computed(() =>
  confirmState.danger
    ? 'bg-destructive/12 text-destructive ring-destructive/25'
    : 'bg-primary/12 text-primary ring-primary/25',
)

function handleOpen(value: boolean) {
  if (!value) resolveConfirm(false)
}
</script>

<template>
  <DialogRoot :open="open" @update:open="handleOpen">
    <DialogPortal>
      <DialogOverlay
        class="data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 fixed inset-0 z-50 bg-black/60 backdrop-blur-[2px]"
      />
      <DialogContent
        class="bg-card text-card-foreground data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95 fixed top-1/2 left-1/2 z-50 w-[min(28rem,92vw)] -translate-x-1/2 -translate-y-1/2 rounded-2xl border p-6 shadow-2xl duration-150 outline-none"
      >
        <div class="flex items-start gap-4">
          <div
            :class="cn('flex size-11 shrink-0 items-center justify-center rounded-full ring-1', tone)"
          >
            <component :is="icon" class="size-5" />
          </div>
          <div class="min-w-0 flex-1 pt-1">
            <DialogTitle class="text-base leading-snug font-semibold tracking-tight">
              {{ confirmState.title }}
            </DialogTitle>
            <DialogDescription
              v-if="confirmState.description"
              class="text-muted-foreground mt-1.5 text-sm leading-relaxed break-words whitespace-pre-wrap"
            >
              {{ confirmState.description }}
            </DialogDescription>
          </div>
        </div>

        <div class="mt-6 flex items-center justify-end gap-2">
          <Button variant="outline" size="sm" class="min-w-20" @click="resolveConfirm(false)">
            {{ confirmState.cancelText }}
          </Button>
          <Button
            :variant="confirmState.danger ? 'destructive' : 'default'"
            size="sm"
            class="min-w-20"
            @click="resolveConfirm(true)"
          >
            {{ confirmState.confirmText }}
          </Button>
        </div>
      </DialogContent>
    </DialogPortal>
  </DialogRoot>
</template>
