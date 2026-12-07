<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import { CheckIcon, HardDriveIcon, PlusIcon, RefreshCwIcon } from '@lucide/vue'
import GameIcon from '@/components/GameIcon.vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Separator } from '@/components/ui/separator'
import { Spinner } from '@/components/ui/spinner'
import { apiCall } from '@/lib/api'
import { notice } from '@/lib/notice'
import { normalizePath, refreshConfig, refreshScan, store, type ScanCandidate } from '@/lib/store'

let timer: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  refreshScan()
  timer = setInterval(refreshScan, 1500)
})

onUnmounted(() => {
  if (timer) clearInterval(timer)
})

const order = ['Steam', 'Epic', 'WeGame', '本地磁盘']

const groups = computed(() => {
  const results = store.scan.results || []
  // 未知来源也要显示出来，否则新增的扫描阶段结果会被静默吞掉
  const sources = Array.from(new Set(results.map(r => r.source).filter(Boolean)))
  sources.sort((a, b) => {
    const ia = order.indexOf(a)
    const ib = order.indexOf(b)
    return (ia === -1 ? order.length : ia) - (ib === -1 ? order.length : ib)
  })
  return sources.map(source => ({
    source,
    items: results.filter(r => r.source === source),
  }))
})

function isAdded(candidate: ScanCandidate): boolean {
  const target = normalizePath(candidate.install_dir)
  if (!target) return false
  return (store.settings?.games ?? []).some(
    g => g.install_dir && normalizePath(g.install_dir) === target,
  )
}

async function startScan() {
  try {
    await apiCall('start_scan')
    refreshScan()
  } catch (e) {
    notice.error('无法开始扫描', String(e))
  }
}

async function addOne(candidate: ScanCandidate) {
  try {
    const r = await apiCall<{ added: number }>('add_games', [candidate])
    if (r.added) {
      notice.success(`已添加「${candidate.name}」`, '这个游戏退出后会自动暂停雷神加速时长')
    } else {
      notice.info('该游戏已在列表中')
    }
    refreshConfig()
  } catch (e) {
    notice.error('添加失败', String(e))
  }
}

async function addAll() {
  const pending = (store.scan.results || []).filter(c => !isAdded(c))
  if (!pending.length) {
    notice.info('扫描结果里的游戏都已添加过了')
    return
  }
  try {
    const r = await apiCall<{ added: number }>('add_games', pending)
    notice.success(`已添加 ${r.added} 个游戏`, '它们退出后都会自动暂停雷神加速时长')
    refreshConfig()
  } catch (e) {
    notice.error('批量添加失败', String(e))
  }
}

</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex items-center justify-between">
      <div>
        <h2 class="text-lg font-semibold tracking-tight">扫描磁盘游戏</h2>
        <p class="text-muted-foreground text-sm">
          自动识别 Steam / Epic / WeGame 游戏库与本地磁盘上安装的游戏
        </p>
      </div>
      <div class="flex gap-2">
        <Button
          v-if="store.scan.results.length"
          variant="outline"
          :disabled="store.scan.running"
          @click="addAll"
        >
          <PlusIcon data-icon="inline-start" />
          一键添加全部
        </Button>
        <Button :disabled="store.scan.running" @click="startScan">
          <RefreshCwIcon data-icon="inline-start" :class="store.scan.running ? 'animate-spin' : ''" />
          {{ store.scan.running ? '扫描中…' : '开始扫描' }}
        </Button>
      </div>
    </div>

    <Card>
      <CardHeader>
        <CardTitle>扫描结果</CardTitle>
        <CardDescription>{{ store.scan.phase }}</CardDescription>
      </CardHeader>
      <CardContent class="flex flex-col gap-4">
        <div v-if="store.scan.running" class="flex items-center gap-3">
          <Spinner class="text-primary size-4" />
          <div class="bg-muted relative h-1 flex-1 overflow-hidden rounded-full">
            <div class="bg-primary absolute inset-y-0 w-1/3 animate-[progress-indeterminate_1.6s_ease-in-out_infinite]" />
          </div>
          <span class="text-muted-foreground shrink-0 text-xs">
            已发现 {{ store.scan.found }} 个
          </span>
        </div>

        <ScrollArea class="h-[min(560px,calc(100vh-300px))] pr-3">
          <div v-if="!groups.length" class="text-muted-foreground flex flex-col items-center gap-2 py-16 text-sm">
            <HardDriveIcon class="size-8 opacity-40" />
            <template v-if="store.scan.running">正在扫描磁盘，请稍候…</template>
            <template v-else>暂无结果，点击「开始扫描」识别磁盘上的游戏</template>
          </div>

          <div v-for="group in groups" v-else :key="group.source" class="flex flex-col gap-3">
            <div class="flex items-center gap-2">
              <Badge :variant="group.source === '本地磁盘' ? 'outline' : 'secondary'">
                {{ group.source }}
              </Badge>
              <span class="text-muted-foreground text-xs">{{ group.items.length }} 个游戏</span>
              <Separator class="flex-1" />
            </div>
            <div class="flex flex-col gap-1.5">
              <div
                v-for="candidate in group.items"
                :key="candidate.install_dir"
                class="border-border/60 flex items-center gap-3 rounded-lg border px-3 py-2"
              >
                <GameIcon :game="candidate" size-class="size-9" rounded-class="rounded-lg" />
                <div class="min-w-0 flex-1">
                  <p class="truncate text-sm font-medium">
                    {{ candidate.name }}
                  </p>
                  <p class="text-muted-foreground truncate font-mono text-xs">
                    {{ candidate.install_dir }}
                  </p>
                </div>
                <span class="text-muted-foreground hidden shrink-0 text-xs md:inline">
                  {{ candidate.exes.length }} 个进程特征
                </span>
                <Button
                  size="sm"
                  :variant="isAdded(candidate) ? 'secondary' : 'outline'"
                  :disabled="isAdded(candidate)"
                  class="shrink-0"
                  @click="addOne(candidate)"
                >
                  <CheckIcon v-if="isAdded(candidate)" data-icon="inline-start" />
                  <PlusIcon v-else data-icon="inline-start" />
                  {{ isAdded(candidate) ? '已添加' : '添加' }}
                </Button>
              </div>
            </div>
          </div>
        </ScrollArea>
      </CardContent>
    </Card>
  </div>
</template>
