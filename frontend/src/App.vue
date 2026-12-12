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
  <div class="bg-background text-foreground relative flex min-h-screen flex-col">
    <!-- 静态背景光晕：纯 CSS 渐变，一次绘制，无动画与滤镜 -->
    <div aria-hidden="true" class="app-glow pointer-events-none absolute inset-x-0 top-0 h-72" />

    <!-- 顶栏 -->
    <header class="bg-background sticky top-0 z-10 border-b">
      <div class="mx-auto flex w-full max-w-6xl items-center gap-3 px-6 py-3">
        <img
          src="/logo.png"
          alt="雷神守护"
          width="40"
          height="40"
          class="size-9 shrink-0 rounded-lg ring-1 ring-foreground/10"
        />
        <h1 class="truncate text-base font-semibold tracking-tight">雷神守护</h1>
        <div class="ml-auto">
          <Badge :variant="store.connected ? 'secondary' : 'destructive'" class="gap-1.5">
            <span
              class="inline-block size-1.5 rounded-full"
              :class="store.connected ? 'bg-primary' : 'bg-destructive'"
            />
            {{ store.connected ? '守护运行中' : '连接中' }}
          </Badge>
        </div>
      </div>
    </header>

    <!-- 主体 -->
    <main class="relative mx-auto w-full max-w-6xl flex-1 px-6 py-4">
      <Tabs default-value="dashboard" class="gap-4">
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

    <NoticePopup />
    <ConfirmPopup />
  </div>
</template>
