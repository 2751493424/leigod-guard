<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import {
  KeyRoundIcon,
  LogInIcon,
  MousePointerClickIcon,
  RotateCcwIcon,
  SaveIcon,
  ScanSearchIcon,
  ShieldCheckIcon,
  Trash2Icon,
  TriangleAlertIcon,
} from '@lucide/vue'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Field, FieldDescription, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Separator } from '@/components/ui/separator'
import { Switch } from '@/components/ui/switch'
import { apiCall } from '@/lib/api'
import { confirmAction } from '@/lib/confirm'
import { notice } from '@/lib/notice'
import { refreshConfig, refreshStatus, store } from '@/lib/store'

const form = reactive({
  interval: 5,
  grace_seconds: 120,
  auto_recover: true,
  auto_refresh_client: true,
  pause_via_client: true,
})

const tokenInput = reactive({ value: '' })

watch(
  () => store.settings,
  (settings) => {
    if (settings) {
      form.interval = settings.interval
      form.grace_seconds = settings.grace_seconds
      form.auto_recover = settings.auto_recover
      form.auto_refresh_client = settings.auto_refresh_client ?? true
      form.pause_via_client = settings.pause_via_client ?? true
    }
  },
  { immediate: true },
)

const leigod = computed(() => store.status?.monitor?.leigod ?? null)
const shutdownGuard = computed(() => !!store.status?.shutdown_guard)

const autostart = computed({
  get: () => !!store.settings?.autostart,
  set: (value: boolean) => {
    void toggleAutostart(value)
  },
})

// 字段缺失时（旧后端）按「有权限」处理，避免误提示
const elevated = computed(() => store.settings?.elevated !== false)
const autostartMode = computed(() => store.settings?.autostart_mode ?? '')
const autostartHint = computed(() => {
  if (!store.settings?.autostart) {
    return '关机后重新开机自动运行，便于补上「关机时没来得及暂停」的时长（以最高权限启动）'
  }
  if (autostartMode.value === 'task') {
    return '已用计划任务以最高权限启动，开机后可以直接同步雷神界面'
  }
  return '当前是普通权限启动，界面同步会失败；关掉再打开一次自启即可升级为最高权限'
})

const restartPending = ref(false)

async function restartElevated() {
  if (restartPending.value) return
  restartPending.value = true
  try {
    const r = await apiCall<{ ok: boolean; msg: string }>('restart_elevated')
    if (r.ok) {
      notice.info('正在重启', r.msg || '稍等窗口重新打开')
    } else {
      notice.error('提权失败', r.msg || '可以关闭程序后手动右键「以管理员身份运行」')
    }
  } catch (e) {
    notice.error('提权失败', String(e))
  } finally {
    restartPending.value = false
  }
}

async function toggleAutostart(enabled: boolean) {
  try {
    const r = await apiCall<{ ok: boolean; autostart: boolean }>('set_autostart', enabled)
    notice.success(
      r.autostart ? '已开启开机自动启动' : '已关闭开机自动启动',
      r.autostart ? '下次开机后会自动运行，继续守护加速时长' : '下次开机需要手动打开本程序',
    )
    refreshConfig()
  } catch (e) {
    notice.error('设置开机自启失败', String(e))
    refreshConfig()
  }
}

// 「雷神启动时自动运行本工具」：后台有个极轻的看门狗盯着 leigod.exe，
// 雷神一出现就把主程序拉起来并收进任务栏，平时不用一直开着本程序。
const watchLeigod = computed({
  get: () => !!store.settings?.watch_leigod,
  set: (value: boolean) => {
    void toggleWatchLeigod(value)
  },
})

const watchHint = computed(() => {
  if (!store.settings?.watch_leigod) {
    return '平时不用打开本程序：雷神一启动就自动运行它，并直接收进任务栏。与下面的「开机自动启动」二选一即可'
  }
  if (store.settings?.watch_leigod_mode === 'task') {
    return store.settings?.watcher_running
      ? '已生效：雷神启动时会自动运行本工具，以最高权限启动（界面同步可用）。雷神开着时手动关掉本程序不会再被拉起'
      : '已注册，但看门狗暂时没在跑；关掉再打开一次开关即可立刻启动'
  }
  return '已生效，但当前是普通权限；关掉再打开一次开关可升级为最高权限（界面同步需要）'
})

async function toggleWatchLeigod(enabled: boolean) {
  try {
    const r = await apiCall<{ ok: boolean; watch_leigod: boolean }>('set_watch_leigod', enabled)
    notice.success(
      r.watch_leigod ? '已开启：雷神一启动就自动运行本工具' : '已关闭：雷神启动时不再自动运行',
      r.watch_leigod
        ? '看门狗已在后台待命，它只盯着雷神进程，几乎不占资源'
        : '之后需要自己打开本程序',
    )
    refreshConfig()
  } catch (e) {
    notice.error('设置失败', String(e))
    refreshConfig()
  }
}

async function openLogin() {
  try {
    const r = await apiCall<{ ok: boolean; msg: string }>('open_login')
    notice.info('已打开雷神登录窗口', r.msg || '请在弹出的窗口中完成登录（含验证码），登录成功后会自动抓取令牌')
  } catch (e) {
    notice.error('无法打开登录窗口', String(e))
  }
}

async function saveToken() {
  const token = tokenInput.value.trim()
  if (!token) {
    notice.error('请先粘贴账号令牌', '从雷神官网登录后在浏览器本地存储里取出 account_token 再粘贴过来')
    return
  }
  try {
    const r = await apiCall<{ ok: boolean; username: string }>('set_token', token)
    notice.success('令牌已保存', r.username ? `当前账号：${r.username}` : '令牌已加密保存到本机')
    tokenInput.value = ''
  } catch (e) {
    notice.error('令牌校验失败', String(e))
  }
}

async function testToken() {
  try {
    const r = await apiCall<{ ok: boolean; info: { username: string; paused: boolean } }>('test_token')
    const paused = r.info?.paused ? '已暂停' : '加速中'
    notice.success('令牌有效', r.info?.username ? `${r.info.username} · 当前${paused}` : '')
  } catch (e) {
    notice.error('令牌无效或已过期', String(e))
  }
}

async function saveSettings() {
  try {
    await apiCall('save_settings', {
      interval: form.interval,
      grace_seconds: form.grace_seconds,
      auto_recover: form.auto_recover,
      auto_refresh_client: form.auto_refresh_client,
      pause_via_client: form.pause_via_client,
    })
    notice.success('设置已保存', '守护进程会立即按新参数运行')
    refreshConfig()
  } catch (e) {
    notice.error('保存失败', String(e))
  }
}

const probePending = ref(false)
const learnPending = ref(false)
const learnedPoint = ref(false)
const dumpPending = ref(false)

async function dumpControls() {
  if (dumpPending.value) return
  dumpPending.value = true
  try {
    const r = await apiCall<{ ok: boolean; msg: string; count: number }>('dump_uia')
    if (r.ok) {
      notice.success('已导出控件树', `${r.msg}（共 ${r.count} 个控件）`)
    } else {
      notice.error('导出失败', r.msg || '客户端可能没在运行')
    }
  } catch (e) {
    notice.error('导出失败', String(e))
  } finally {
    dumpPending.value = false
  }
}

onMounted(async () => {
  try {
    const r = await apiCall<{ learned_point: boolean }>('sync_client_available')
    learnedPoint.value = !!r.learned_point
  } catch {
    // 后端没起来时忽略，不影响设置页
  }
})

async function learnPausePoint() {
  if (learnPending.value) return
  learnPending.value = true
  notice.info(
    '请在 25 秒内依次点击两次',
    '① 切到雷神，点上方的「暂停时长」（会真的暂停，正常）；② 弹出「温馨提示」后，再点一次里面的「确定」。不要点下面的「暂停加速」',
  )
  try {
    const r = await apiCall<{ ok: boolean; msg: string }>('learn_pause_point', 25)
    if (r.ok) {
      learnedPoint.value = true
      notice.success('已记住按钮位置', r.msg)
    } else {
      notice.error(
        '没记录到两次点击',
        r.msg || '要先点上方的「暂停时长」，再在弹窗出现后点一次「确定」',
      )
    }
  } catch (e) {
    notice.error('学习失败', String(e))
  } finally {
    learnPending.value = false
  }
}

async function clearPausePoint() {
  try {
    await apiCall('clear_pause_point')
    learnedPoint.value = false
    notice.success('已清除示教位置', '下次会自动重新识别界面按钮')
  } catch (e) {
    notice.error('清除失败', String(e))
  }
}

async function testPauseButton() {
  if (probePending.value) return
  probePending.value = true
  try {
    const r = await apiCall<{ ok: boolean; msg: string; buttons?: string[] }>('probe_pause_button')
    if (r.ok) {
      notice.success('已识别到暂停时长按钮', r.msg)
    } else {
      notice.error(
        '没识别到暂停时长按钮',
        r.msg || '点「学习暂停时长按钮」教它一次：切到雷神，亲手点上方的「暂停时长」（不是下面的「暂停加速」）',
      )
    }
  } catch (e) {
    notice.error('识别失败', String(e))
  } finally {
    probePending.value = false
  }
}

const gameCount = computed(() => store.settings?.games?.length ?? 0)

async function runReset(scope: 'settings' | 'games' | 'all') {
  try {
    const r = await apiCall<{ games_removed: number }>('reset_app', scope)
    tokenInput.value = ''
    refreshConfig()
    refreshStatus()
    const summaries: Record<typeof scope, { title: string; description: string }> = {
      settings: {
        title: '已恢复默认参数',
        description: '轮询 5 秒、退出宽限期 120 秒、自动恢复开启；游戏与令牌保持不变。',
      },
      games: {
        title: '游戏列表已清空',
        description: r.games_removed
          ? `共移除 ${r.games_removed} 个监控游戏，需要时可到「扫描添加」重新添加。`
          : '列表原本就是空的，没有需要移除的游戏。',
      },
      all: {
        title: '已完全重置',
        description: '游戏列表、账号令牌、运行记录均已清空，参数恢复默认，开机自启与「雷神启动时自动运行」均已关闭。重新使用需要再登录一次雷神账号。',
      },
    }
    notice.success(summaries[scope].title, summaries[scope].description)
  } catch (e) {
    notice.error('重置失败', String(e))
  }
}

async function resetSettings() {
  const ok = await confirmAction({
    title: '恢复默认参数？',
    description: '轮询间隔回到 5 秒、退出宽限期回到 120 秒、自动恢复开启。游戏列表与账号令牌不受影响。',
    confirmText: '恢复默认',
  })
  if (ok) await runReset('settings')
}

async function clearGames() {
  const ok = await confirmAction({
    title: '清空游戏列表？',
    description: gameCount.value
      ? `将移除全部 ${gameCount.value} 个监控游戏，移除后不再自动识别它们的进程，此操作无法撤销。`
      : '当前还没有添加任何游戏。',
    confirmText: '清空列表',
    danger: true,
  })
  if (ok) await runReset('games')
}

async function resetAll() {
  const ok = await confirmAction({
    title: '完全重置到初始状态？',
    description:
      '会清空游戏列表、删除已保存的账号令牌、参数恢复默认、清空运行记录，并关闭开机自启。\n此操作无法撤销，之后需要重新登录雷神账号。',
    confirmText: '全部重置',
    danger: true,
  })
  if (ok) await runReset('all')
}
</script>

<template>
  <div class="grid gap-5 lg:grid-cols-2">
    <!-- 账号令牌 -->
    <Card>
      <CardHeader>
        <CardTitle class="flex items-center gap-2">
          <KeyRoundIcon class="size-5" />
          雷神账号令牌
        </CardTitle>
        <CardDescription>
          雷神官网登录已加验证码，需要通过令牌(account_token)调用暂停接口
        </CardDescription>
      </CardHeader>
      <CardContent class="flex flex-col gap-4">
        <div class="flex flex-wrap items-center gap-2">
          <template v-if="leigod?.configured">
            <Badge variant="secondary">令牌：{{ store.settings?.token_masked }}</Badge>
            <Badge :variant="leigod.token_valid === false ? 'destructive' : 'default'">
              {{ leigod.token_valid === false ? '已失效' : leigod.token_valid === true ? '有效' : '未验证' }}
            </Badge>
          </template>
          <Badge v-else variant="destructive">未配置</Badge>
          <span class="text-muted-foreground text-xs">令牌约 7 天过期，过期后重新登录一次即可</span>
        </div>

        <p class="text-muted-foreground flex items-center gap-1.5 text-xs">
          <ShieldCheckIcon class="size-3.5 shrink-0" />
          令牌以加密形式保存，仅当前 Windows 账户可解密；换账户或换机器后需重新登录
        </p>

        <Button size="lg" @click="openLogin">
          <LogInIcon data-icon="inline-start" />
          打开雷神官网登录（推荐 · 自动抓取令牌）
        </Button>
        <p class="text-muted-foreground text-xs">
          会弹出内嵌浏览器窗口，完成登录（含验证码）后自动保存令牌并关闭窗口
        </p>

        <Separator />

        <FieldGroup>
          <Field>
            <FieldLabel for="token">手动粘贴令牌</FieldLabel>
            <div class="flex gap-2">
              <Input
                id="token"
                v-model="tokenInput.value"
                placeholder="粘贴 account_token（长字符串）"
                class="font-mono"
                autocomplete="off"
              />
              <Button variant="outline" class="shrink-0" @click="saveToken">
                <SaveIcon data-icon="inline-start" />
                保存
              </Button>
            </div>
            <FieldDescription>
              获取方式：浏览器登录 leigod.com 后按 F12，在 Console 执行
              <code class="bg-muted rounded px-1 py-0.5 font-mono text-[11px]">
                JSON.parse(localStorage.getItem('account_token')).account_token
              </code>
            </FieldDescription>
          </Field>
        </FieldGroup>

        <Button variant="ghost" size="sm" class="self-start" :disabled="!leigod?.configured" @click="testToken">
          <ShieldCheckIcon data-icon="inline-start" />
          检测当前令牌
        </Button>
      </CardContent>
    </Card>

    <!-- 守护参数 -->
    <Card>
      <CardHeader>
        <CardTitle>守护参数</CardTitle>
        <CardDescription>调整监控灵敏度与自动暂停行为</CardDescription>
      </CardHeader>
      <CardContent class="flex flex-col gap-5">
        <FieldGroup>
          <Field>
            <FieldLabel for="grace">退出宽限期（秒）</FieldLabel>
            <Input
              id="grace"
              v-model.number="form.grace_seconds"
              type="number"
              :min="0"
              :max="3600"
            />
            <FieldDescription>
              游戏退出后等待多少秒再自动暂停，防止误判或临时重启游戏（建议 60 ~ 300）
            </FieldDescription>
          </Field>

          <Field>
            <FieldLabel for="interval">进程轮询间隔（秒）</FieldLabel>
            <Input
              id="interval"
              v-model.number="form.interval"
              type="number"
              :min="2"
              :max="60"
            />
            <FieldDescription>检测游戏进程的频率，越小响应越快（建议 3 ~ 10）</FieldDescription>
          </Field>

          <Field>
            <div class="flex items-center justify-between gap-4">
              <div class="min-w-0">
                <FieldLabel>游戏启动时自动恢复加速</FieldLabel>
                <FieldDescription>
                  开始游戏时若时长处于暂停状态，自动调用恢复接口，免手动操作
                </FieldDescription>
              </div>
              <Switch v-model="form.auto_recover" />
            </div>
          </Field>

          <Field>
            <div class="flex items-start justify-between gap-4">
              <div class="min-w-0">
                <FieldLabel>暂停后用点击同步雷神界面</FieldLabel>
                <FieldDescription>
                  暂停时长始终由官方接口完成（最准）。这一步只管界面：优先按示教位置点雷神上方的
                  「暂停时长」+ 弹窗「确定」，让界面立刻显示已暂停，不用重启客户端。
                  点击时会短暂切到雷神，点完立刻把原来的窗口和鼠标位置还给你，不抢焦点；
                  雷神最小化或收在托盘时会先自动调出来点，点完再收回原样，不用你手动打开。
                  只会点红底的「暂停时长」：那位置变成蓝色「开始时长」就绝不点击，也不会重复点第二次。
                  按钮位置已内置在软件里，别人装了也能直接用；
                  位置对不上时再点「学习」重教一次。下面的「暂停加速」只停游戏不停计时，绝不能点
                </FieldDescription>
                <div class="mt-2 flex flex-wrap items-center gap-2">
                  <Button variant="outline" size="sm" :disabled="probePending" @click="testPauseButton">
                    <ScanSearchIcon />
                    测试识别
                  </Button>
                  <Button variant="outline" size="sm" :disabled="learnPending" @click="learnPausePoint">
                    <MousePointerClickIcon />
                    {{ learnPending ? '等待两次点击…' : '学习暂停时长 + 确定' }}
                  </Button>
                  <Button variant="outline" size="sm" :disabled="dumpPending" @click="dumpControls">
                    {{ dumpPending ? '导出中…' : '导出控件树' }}
                  </Button>
                  <Button
                    v-if="learnedPoint"
                    variant="ghost"
                    size="sm"
                    class="text-muted-foreground"
                    @click="clearPausePoint"
                  >
                    清除
                  </Button>
                </div>
              </div>
              <Switch v-model="form.pause_via_client" />
            </div>
          </Field>

          <Field>
            <div class="flex items-center justify-between gap-4">
              <div class="min-w-0">
                <FieldLabel>界面还是不一致时重启客户端</FieldLabel>
                <FieldDescription>
                  点界面失败（客户端改版、界面不在加速页）时，重启一次客户端让它重新读账号状态
                  （约 10 秒，仅在没有游戏运行、账号已暂停时执行）
                </FieldDescription>
              </div>
              <Switch v-model="form.auto_refresh_client" />
            </div>
          </Field>

          <Field>
            <div class="flex items-center justify-between gap-4">
              <div class="min-w-0">
                <FieldLabel>雷神启动时自动运行本工具</FieldLabel>
                <FieldDescription>{{ watchHint }}</FieldDescription>
              </div>
              <Switch v-model="watchLeigod" />
            </div>
          </Field>

          <Field>
            <div class="flex items-center justify-between gap-4">
              <div class="min-w-0">
                <FieldLabel>开机自动启动</FieldLabel>
                <FieldDescription>{{ autostartHint }}</FieldDescription>
              </div>
              <Switch v-model="autostart" />
            </div>
          </Field>
        </FieldGroup>

        <Button class="self-start" @click="saveSettings">
          <SaveIcon data-icon="inline-start" />
          保存设置
        </Button>

        <Alert v-if="!elevated">
          <AlertTitle class="flex items-center gap-2">
            <TriangleAlertIcon class="size-4" />
            当前是普通权限，界面同步用不了
          </AlertTitle>
          <AlertDescription class="flex flex-col gap-2">
            <span>
              雷神客户端以管理员身份运行，需要同级权限才能点「暂停时长」。时长暂停本身由官方接口完成，
              不受影响，只是客户端界面不会跟着变成「已暂停」。点下面按钮重启程序即可。
            </span>
            <Button
              class="self-start"
              size="sm"
              :disabled="restartPending"
              @click="restartElevated"
            >
              <ShieldCheckIcon data-icon="inline-start" />
              {{ restartPending ? '正在重启…' : '以管理员重启程序' }}
            </Button>
          </AlertDescription>
        </Alert>

        <Alert>
          <AlertTitle class="flex items-center gap-2">
            <ShieldCheckIcon class="size-4" />
            关机保护：{{ shutdownGuard ? '已生效' : '未生效' }}
          </AlertTitle>
          <AlertDescription class="flex flex-col gap-1.5">
            <span>
              关机 / 注销 / 睡眠前，系统会先通知本程序，程序会抢在这几秒里把加速时长暂停，
              所以「玩完直接关机」也不会白烧时长。
            </span>
            <span>
              若遇到断电、蓝屏、任务管理器强杀等来不及通知的情况，下次启动检测到残留会立刻补一次暂停。
            </span>
          </AlertDescription>
        </Alert>

        <Alert>
          <AlertTitle>工作原理</AlertTitle>
          <AlertDescription>
            程序按设定间隔检测受监控游戏的进程；游戏全部退出并度过宽限期后，
            调用雷神官方接口暂停时长计时。所有数据只留在本机，不会上传到任何服务器。
          </AlertDescription>
        </Alert>
      </CardContent>
    </Card>

    <!-- 重置 -->
    <Card class="lg:col-span-2">
      <CardHeader>
        <CardTitle class="flex items-center gap-2">
          <RotateCcwIcon class="size-5" />
          重置与清理
        </CardTitle>
        <CardDescription>出问题想从头来过时用，每一项都会先弹窗确认</CardDescription>
      </CardHeader>
      <CardContent class="flex flex-col gap-4">
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div class="min-w-0">
            <p class="text-sm font-medium">恢复默认参数</p>
            <p class="text-muted-foreground mt-0.5 text-xs">
              轮询 5 秒、宽限期 120 秒、自动恢复开启；保留游戏列表与账号令牌
            </p>
          </div>
          <Button variant="outline" class="shrink-0 self-start sm:self-auto" @click="resetSettings">
            <RotateCcwIcon data-icon="inline-start" />
            恢复默认
          </Button>
        </div>

        <Separator />

        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div class="min-w-0">
            <p class="text-sm font-medium">
              清空游戏列表
              <span class="text-muted-foreground font-normal">（当前 {{ gameCount }} 个）</span>
            </p>
            <p class="text-muted-foreground mt-0.5 text-xs">
              移除全部监控游戏，其余设置和账号保持不变
            </p>
          </div>
          <Button
            variant="outline"
            class="shrink-0 self-start sm:self-auto"
            :disabled="!gameCount"
            @click="clearGames"
          >
            <Trash2Icon data-icon="inline-start" />
            清空列表
          </Button>
        </div>

        <Separator />

        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div class="min-w-0">
            <p class="text-sm font-medium">完全重置</p>
            <p class="text-muted-foreground mt-0.5 text-xs">
              清空游戏、删除账号令牌、参数恢复默认、清空运行记录，并关闭开机自启
            </p>
          </div>
          <Button variant="destructive" class="shrink-0 self-start sm:self-auto" @click="resetAll">
            <TriangleAlertIcon data-icon="inline-start" />
            完全重置
          </Button>
        </div>
      </CardContent>
    </Card>
  </div>
</template>
