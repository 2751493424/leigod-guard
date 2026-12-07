<script setup lang="ts">
import { computed } from 'vue'
import {
  ClockIcon,
  Gamepad2Icon,
  HourglassIcon,
  PauseIcon,
  PlayIcon,
  RadioIcon,
  RefreshCwIcon,
  ShieldCheckIcon,
  TimerIcon,
} from '@lucide/vue'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { ScrollArea } from '@/components/ui/scroll-area'
import { Separator } from '@/components/ui/separator'
import { Spinner } from '@/components/ui/spinner'
import { apiCall } from '@/lib/api'
import { notice } from '@/lib/notice'
import { refreshStatus, store, type EventItem } from '@/lib/store'

const monitor = computed(() => store.status?.monitor ?? null)
const leigod = computed(() => monitor.value?.leigod ?? null)
const accel = computed(() => monitor.value?.accel ?? null)

/** 雷神客户端当前在加速什么（读客户端日志得到的实时状态） */
const accelState = computed(() => {
  const a = accel.value
  if (!a || !a.client_running) {
    return { text: '雷神加速器未运行', tone: 'idle' as const, detail: '' }
  }
  const paused = leigod.value?.paused === true
  if (a.accelerating && a.game_name) {
    // 暂停是通过官方接口做的，客户端界面可能还停在「加速中」，别让人以为没生效
    if (paused) {
      return {
        text: `已暂停计时（客户端仍显示加速中：${a.game_name}）`,
        tone: 'idle' as const,
        detail: '时长由官方接口暂停，随后点客户端「暂停时长」+「确定」同步界面；同步按钮也会尝试点击',
      }
    }
    return {
      text: `正在加速：${a.game_name}`,
      tone: 'active' as const,
      detail: a.line_name || '',
    }
  }
  if (!a.log_found) {
    return { text: '读不到客户端加速状态，将仅按游戏进程判断', tone: 'warn' as const, detail: '' }
  }
  return { text: '客户端已开启，当前没有加速中的游戏', tone: 'idle' as const, detail: '' }
})

const timeStateText = computed(() => {
  if (!leigod.value?.configured) return '未绑定账号'
  if (leigod.value.paused === true) return '已暂停 · 时长正在节省'
  if (leigod.value.paused === false) return '加速中 · 时长正在消耗'
  return '状态未知'
})

const monitorStateText = computed(() => {
  const m = monitor.value
  if (!m) return ''
  if (m.state === 'playing') return '游戏运行中'
  if (m.state === 'grace') return `游戏已退出，${m.grace_remaining}s 后自动暂停`
  return '待机中 · 等待游戏启动'
})

/** 剩余时长偏少（不足 1 小时）时高亮提醒 */
const remainLow = computed(() => {
  const sec = leigod.value?.remain_seconds ?? 0
  return sec > 0 && sec < 3600
})

const typeMeta: Record<string, { label: string; variant: 'default' | 'secondary' | 'destructive' | 'outline' }> = {
  game_start: { label: '游戏启动', variant: 'default' },
  game_exit: { label: '游戏退出', variant: 'secondary' },
  pause_ok: { label: '自动暂停', variant: 'default' },
  pause_manual: { label: '手动暂停', variant: 'default' },
  recover_ok: { label: '自动恢复', variant: 'default' },
  recover_manual: { label: '手动恢复', variant: 'default' },
  pause_error: { label: '暂停失败', variant: 'destructive' },
  pause_click_fail: { label: '点击未成', variant: 'outline' },
  pause_verified: { label: '暂停核验', variant: 'outline' },
  pause_verify_failed: { label: '暂停失效', variant: 'destructive' },
  session_stopped: { label: '界面同步', variant: 'outline' },
  session_stop_fail: { label: '同步失败', variant: 'outline' },
  recover_error: { label: '恢复失败', variant: 'destructive' },
  token: { label: '账号令牌', variant: 'outline' },
  game_add: { label: '添加游戏', variant: 'outline' },
  game_remove: { label: '移除游戏', variant: 'outline' },
  auto_add: { label: '自动识别', variant: 'default' },
  auto_add_fail: { label: '识别失败', variant: 'destructive' },
  orphan_accel: { label: '残留加速', variant: 'secondary' },
  accel_blind: { label: '状态提示', variant: 'outline' },
  pause_shutdown: { label: '关机暂停', variant: 'default' },
  startup_pause: { label: '开机补暂停', variant: 'default' },
  autostart: { label: '开机自启', variant: 'outline' },
  reset: { label: '重置', variant: 'outline' },
  scan: { label: '扫描', variant: 'outline' },
}

function metaOf(event: EventItem) {
  return typeMeta[event.type] ?? { label: event.type, variant: 'outline' as const }
}

function formatTime(ts: number): string {
  const d = new Date(ts)
  const now = new Date()
  const hm = d.toLocaleTimeString('zh-CN', { hour12: false })
  if (d.toDateString() === now.toDateString()) return hm
  return `${d.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' })} ${hm}`
}

async function doPause() {
  try {
    const r = await apiCall<{ ok: boolean; msg: string }>('pause_now')
    notice.success('已暂停加速时长', r.msg || '')
  } catch (e) {
    notice.error('暂停失败', String(e))
  }
}

async function doSyncClient() {
  try {
    const r = await apiCall<{ ok: boolean; msg: string }>('sync_client')
    if (r.ok) {
      notice.success('已同步客户端界面', r.msg || '已点掉客户端的加速状态')
    } else {
      notice.error('刷新失败', r.msg || '雷神客户端可能没在运行')
    }
    await refreshStatus()
  } catch (e) {
    notice.error('刷新失败', String(e))
  }
}

async function doRecover() {
  try {
    const r = await apiCall<{ ok: boolean; msg: string }>('recover_now')
    notice.success('已恢复加速时长', r.msg || '')
  } catch (e) {
    notice.error('恢复失败', String(e))
  }
}
</script>

<template>
  <div v-if="!store.status" class="text-muted-foreground flex flex-col items-center gap-3 py-24">
    <Spinner class="size-6" />
    <p class="text-sm">正在连接后端服务…</p>
  </div>

  <div v-else class="flex flex-col gap-5">
    <div class="grid gap-5 lg:grid-cols-5">
      <!-- 时长状态卡 -->
      <Card class="lg:col-span-3">
        <CardHeader>
          <CardTitle class="flex items-center gap-2">
            <ShieldCheckIcon class="text-primary size-5" />
            加速时长状态
          </CardTitle>
          <CardDescription>
            {{ leigod?.username ? `账号：${leigod.username}` : '尚未绑定雷神账号' }}
            <template v-if="leigod?.expire_text">
              · 有效期至 {{ leigod.expire_text }}
            </template>
          </CardDescription>
          <CardAction class="flex gap-2">
            <Button size="sm" :disabled="!leigod?.configured" @click="doPause">
              <PauseIcon data-icon="inline-start" />
              立即暂停
            </Button>
            <Button size="sm" variant="outline" :disabled="!leigod?.configured" @click="doRecover">
              <PlayIcon data-icon="inline-start" />
              立即恢复
            </Button>
          </CardAction>
        </CardHeader>
        <CardContent class="flex flex-col gap-4">
          <div class="flex items-center gap-4">
            <div
              class="flex size-14 shrink-0 items-center justify-center rounded-2xl"
              :class="leigod?.paused === true
                ? 'bg-primary/15 text-primary'
                : leigod?.paused === false
                  ? 'bg-destructive/15 text-destructive'
                  : 'bg-muted text-muted-foreground'"
            >
              <TimerIcon class="size-7" />
            </div>
            <div class="min-w-0">
              <p class="text-2xl font-semibold tracking-tight">
                {{ timeStateText }}
              </p>
              <p class="text-muted-foreground mt-1 text-sm">
                监控 {{ store.status.games_count }} 个游戏
                （启用 {{ store.status.enabled_count }} 个）
              </p>
            </div>
          </div>
          <div
            class="border-border/60 flex items-center justify-between gap-3 rounded-xl border px-4 py-3"
            :class="remainLow ? 'bg-destructive/10 border-destructive/40' : 'bg-muted/40'"
          >
            <div class="text-muted-foreground flex items-center gap-2 text-sm">
              <HourglassIcon class="size-4" />
              剩余可用时长
            </div>
            <div class="flex items-center gap-2">
              <span
                class="text-xl font-semibold tracking-tight tabular-nums"
                :class="remainLow ? 'text-destructive' : ''"
              >
                {{ leigod?.remain_text || '—' }}
              </span>
              <Badge v-if="remainLow" variant="destructive">余量不足 1 小时</Badge>
            </div>
          </div>
          <Alert v-if="leigod?.last_error" variant="destructive">
            <AlertTitle>雷神接口异常</AlertTitle>
            <AlertDescription>{{ leigod.last_error }}</AlertDescription>
          </Alert>
          <Alert v-else-if="leigod && leigod.configured && leigod.token_valid === false" variant="destructive">
            <AlertTitle>账号令牌可能已失效</AlertTitle>
            <AlertDescription>
              令牌约 7 天过期，请到「设置」重新打开登录窗口刷新一次即可。
            </AlertDescription>
          </Alert>
          <Alert v-else-if="!store.status.token_configured">
            <AlertTitle>第一步：绑定雷神账号</AlertTitle>
            <AlertDescription>
              到「设置」打开雷神官网登录窗口，登录成功后令牌自动保存，守护功能即可生效。
            </AlertDescription>
          </Alert>
        </CardContent>
      </Card>

      <!-- 游戏监控卡 -->
      <Card class="lg:col-span-2">
        <CardHeader>
          <CardTitle class="flex items-center gap-2">
            <Gamepad2Icon class="size-5" />
            游戏监控
          </CardTitle>
          <CardDescription>{{ monitorStateText }}</CardDescription>
        </CardHeader>
        <CardContent class="flex flex-col gap-4">
          <div class="flex items-center gap-3">
            <span class="relative flex size-3 shrink-0">
              <span
                v-if="monitor?.state === 'playing'"
                class="bg-primary absolute inline-flex size-full animate-ping rounded-full opacity-60"
              />
              <span
                class="relative inline-flex size-3 rounded-full"
                :class="monitor?.state === 'playing'
                  ? 'bg-primary'
                  : monitor?.state === 'grace'
                    ? 'bg-destructive'
                    : 'bg-muted-foreground/40'"
              />
            </span>
            <p class="text-lg font-medium">
              {{ monitor?.state === 'playing' ? '检测到游戏进程' : monitor?.state === 'grace' ? '宽限期倒计时' : '待机' }}
            </p>
          </div>
          <div v-if="monitor?.running_games?.length" class="flex flex-wrap gap-1.5">
            <Badge v-for="name in monitor.running_games" :key="name" class="gap-1">
              <Gamepad2Icon data-icon="inline-start" />
              {{ name }}
            </Badge>
          </div>
          <div v-else class="text-muted-foreground flex items-center gap-2 text-sm">
            <ClockIcon class="size-4" />
            当前没有受监控的游戏在运行
          </div>
          <Separator />
          <!-- 雷神实时加速状态：客户端在加速什么 -->
          <div class="flex flex-col gap-2">
            <div class="text-muted-foreground flex items-center gap-2 text-xs">
              <RadioIcon class="size-3.5" />
              雷神客户端
            </div>
            <div class="flex items-center gap-2">
              <span class="relative flex size-2.5 shrink-0">
                <span
                  v-if="accelState.tone === 'active'"
                  class="bg-primary absolute inline-flex size-full animate-ping rounded-full opacity-60"
                />
                <span
                  class="relative inline-flex size-2.5 rounded-full"
                  :class="accelState.tone === 'active'
                    ? 'bg-primary'
                    : accelState.tone === 'warn'
                      ? 'bg-destructive'
                      : 'bg-muted-foreground/40'"
                />
              </span>
              <p class="text-sm font-medium">{{ accelState.text }}</p>
            </div>
            <div v-if="accelState.detail" class="text-muted-foreground pl-4.5 text-xs">
              <template v-if="accelState.tone === 'active'">线路 {{ accelState.detail }}</template>
              <template v-else>{{ accelState.detail }}</template>
            </div>
            <p v-if="accel?.auto_added" class="text-muted-foreground pl-4.5 text-xs">
              「{{ accel.auto_added }}」不在列表里，已自动识别并加入监控
            </p>
            <Button
              v-if="accel?.client_running && leigod?.paused === true"
              variant="outline"
              size="sm"
              class="ml-4.5 self-start"
              @click="doSyncClient"
            >
              <RefreshCwIcon />
              同步雷神界面
            </Button>
          </div>
          <Separator />
          <div class="text-muted-foreground flex items-center justify-between text-xs">
            <span>轮询间隔 {{ monitor?.interval ?? 5 }}s</span>
            <span>退出宽限期 {{ monitor?.grace_seconds ?? 120 }}s</span>
          </div>
        </CardContent>
      </Card>
    </div>

    <!-- 事件日志 -->
    <Card>
      <CardHeader>
        <CardTitle>守护日志</CardTitle>
        <CardDescription>自动暂停 / 恢复与游戏进出的历史记录</CardDescription>
      </CardHeader>
      <CardContent>
        <ScrollArea class="h-[300px] pr-3">
          <div v-if="!store.status.events?.length" class="text-muted-foreground py-10 text-center text-sm">
            暂无日志，开始游戏试试吧
          </div>
          <div v-else class="flex flex-col gap-2">
            <div
              v-for="(event, index) in store.status.events"
              :key="`${event.time}-${index}`"
              class="border-border/60 flex items-center gap-3 rounded-lg border px-3 py-2"
            >
              <Badge :variant="metaOf(event).variant" class="w-16 shrink-0 justify-center">
                {{ metaOf(event).label }}
              </Badge>
              <p class="text-foreground/90 min-w-0 flex-1 truncate text-sm">
                {{ event.message }}
              </p>
              <span class="text-muted-foreground shrink-0 font-mono text-xs tabular-nums">
                {{ formatTime(event.time) }}
              </span>
            </div>
          </div>
        </ScrollArea>
      </CardContent>
    </Card>
  </div>
</template>
