<script setup lang="ts">
import { onMounted } from 'vue'
import {
  ActivityIcon,
  Gamepad2Icon,
  HardDriveIcon,
  SettingsIcon,
} from '@lucide/vue'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Badge } from '@/components/ui/badge'
import NoticePopup from '@/components/NoticePopup.vue'
import ConfirmPopup from '@/components/ConfirmPopup.vue'
import { startPolling, store } from '@/lib/store'
import { notice } from '@/lib/notice'
import DashboardTab from '@/components/tabs/DashboardTab.vue'
import GamesTab from '@/components/tabs/GamesTab.vue'
import ScanTab from '@/components/tabs/ScanTab.vue'
import SettingsTab from '@/components/tabs/SettingsTab.vue'

onMounted(() => {
  startPolling()
  window.addEventListener('leigod-token-updated', () => {
    notice.success('账号令牌已自动更新', '已从雷神登录窗口获取到新的令牌')
  })
})
</script>

<template>
  <div class="bg-background text-foreground flex min-h-screen flex-col">
    <!-- 顶栏 -->
    <header class="border-b bg-card/60 sticky top-0 z-10 backdrop-blur">
      <div class="mx-auto flex w-full max-w-6xl items-center gap-3 px-6 py-3.5">
        <img
          src="/logo.png"
          alt="雷神守护"
          width="40"
          height="40"
          class="size-10 shrink-0 rounded-xl"
        />
        <div class="min-w-0">
          <div class="flex items-center gap-2">
            <h1 class="truncate text-base font-semibold tracking-tight">
              雷神守护
            </h1>
            <Badge variant="secondary" class="text-[10px]">
              v{{ store.status?.app.version ?? '1.0.0' }}
            </Badge>
          </div>
          <p class="text-muted-foreground truncate text-xs">
            玩完游戏自动暂停雷神加速时长，不再浪费一分钟
          </p>
        </div>
        <div class="ml-auto flex items-center gap-2">
          <Badge
            :variant="store.connected ? 'secondary' : 'destructive'"
            class="gap-1.5"
          >
            <span
              class="inline-block size-1.5 rounded-full"
              :class="store.connected ? 'bg-primary' : 'bg-destructive'"
            />
            {{ store.connected ? '守护运行中' : '连接后端中' }}
          </Badge>
        </div>
      </div>
    </header>

    <!-- 主体 -->
    <main class="mx-auto w-full max-w-6xl flex-1 px-6 py-5">
      <Tabs default-value="dashboard" class="gap-5">
        <TabsList>
          <TabsTrigger value="dashboard" class="gap-1.5">
            <ActivityIcon data-icon="inline-start" />
            仪表盘
          </TabsTrigger>
          <TabsTrigger value="games" class="gap-1.5">
            <Gamepad2Icon data-icon="inline-start" />
            我的游戏
          </TabsTrigger>
          <TabsTrigger value="scan" class="gap-1.5">
            <HardDriveIcon data-icon="inline-start" />
            扫描添加
          </TabsTrigger>
          <TabsTrigger value="settings" class="gap-1.5">
            <SettingsIcon data-icon="inline-start" />
            设置
          </TabsTrigger>
        </TabsList>

        <TabsContent value="dashboard">
          <DashboardTab />
        </TabsContent>
        <TabsContent value="games">
          <GamesTab />
        </TabsContent>
        <TabsContent value="scan">
          <ScanTab />
        </TabsContent>
        <TabsContent value="settings">
          <SettingsTab />
        </TabsContent>
      </Tabs>
    </main>

    <footer class="mx-auto w-full max-w-6xl px-6 pb-4 text-center text-xs">
      <span class="text-muted-foreground/60">雷神守护 · 玩完就停，不浪费一分钟</span>
    </footer>

    <NoticePopup />
    <ConfirmPopup />
  </div>
</template>
