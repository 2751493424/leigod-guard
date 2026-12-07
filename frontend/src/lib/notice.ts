/**
 * 全局弹窗提示（居中模态），替代原先顶部飘出的 toast。
 *
 * 用法：notice.success('标题')、notice.error('标题', '详细说明')、notice.info(...)
 * 成功/提示类会自动关闭，错误类需要用户点击确认，避免一闪而过看不清。
 */

import { reactive } from 'vue'

export type NoticeKind = 'success' | 'error' | 'info'

export interface NoticeItem {
  id: number
  kind: NoticeKind
  title: string
  description: string
}

/** 自动关闭时长（毫秒），0 表示不自动关闭 */
const AUTO_CLOSE: Record<NoticeKind, number> = {
  success: 2400,
  info: 3000,
  error: 0,
}

export const noticeState = reactive({
  current: null as NoticeItem | null,
})

const queue: NoticeItem[] = []
let seq = 0
let timer: ReturnType<typeof setTimeout> | null = null

function clearTimer() {
  if (timer) {
    clearTimeout(timer)
    timer = null
  }
}

function next() {
  clearTimer()
  const item = queue.shift()
  noticeState.current = item ?? null
  if (!item) return
  const delay = AUTO_CLOSE[item.kind]
  if (delay > 0) timer = setTimeout(() => close(), delay)
}

/** 关闭当前弹窗，并展示队列中的下一条 */
export function closeNotice() {
  if (!noticeState.current) return
  next()
}

export function pushNotice(kind: NoticeKind, title: string, description = '') {
  const duplicated =
    (noticeState.current &&
      noticeState.current.kind === kind &&
      noticeState.current.title === title &&
      noticeState.current.description === description) ||
    queue.some((n) => n.kind === kind && n.title === title && n.description === description)
  if (duplicated) return

  queue.push({ id: ++seq, kind, title, description })
  if (!noticeState.current) next()
}

export const notice = {
  success: (title: string, description = '') => pushNotice('success', title, description),
  error: (title: string, description = '') => pushNotice('error', title, description),
  info: (title: string, description = '') => pushNotice('info', title, description),
}
