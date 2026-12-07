/**
 * 二次确认弹窗（居中模态），用于重置、清空这类不可逆操作。
 *
 * 用法：
 *   const ok = await confirmAction({
 *     title: '清空游戏列表？',
 *     description: '将移除全部 14 个监控游戏，且无法撤销。',
 *     confirmText: '清空',
 *     danger: true,
 *   })
 *   if (!ok) return
 */

import { reactive } from 'vue'

export interface ConfirmOptions {
  title: string
  description?: string
  confirmText?: string
  cancelText?: string
  /** 危险操作用红色确认按钮 + 警示图标 */
  danger?: boolean
}

interface ConfirmState extends Required<ConfirmOptions> {
  open: boolean
  resolve: ((value: boolean) => void) | null
}

export const confirmState = reactive<ConfirmState>({
  open: false,
  title: '',
  description: '',
  confirmText: '确认',
  cancelText: '取消',
  danger: false,
  resolve: null,
})

export function confirmAction(options: ConfirmOptions): Promise<boolean> {
  // 上一次确认还没结束就被新的顶掉：旧的那次按「取消」处理，避免 Promise 悬空
  confirmState.resolve?.(false)

  confirmState.title = options.title
  confirmState.description = options.description ?? ''
  confirmState.confirmText = options.confirmText ?? '确认'
  confirmState.cancelText = options.cancelText ?? '取消'
  confirmState.danger = !!options.danger
  confirmState.open = true

  return new Promise<boolean>((resolve) => {
    confirmState.resolve = resolve
  })
}

/** 关闭并把结果交回调用方（只生效一次） */
export function resolveConfirm(value: boolean) {
  const resolve = confirmState.resolve
  confirmState.resolve = null
  confirmState.open = false
  resolve?.(value)
}
