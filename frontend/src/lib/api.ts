/**
 * 后端调用层：统一走本地 HTTP（POST /api/<方法名>）。
 *
 * 不使用 window.pywebview.api —— pywebview 的 JS 桥在 pythonnet 下会与后端线程
 * 争抢 GIL，导致窗口卡死被系统强制结束。HTTP 方式没有这个隐患，
 * 顺带也让页面可以直接在普通浏览器里打开调试。
 */

interface ApiEnvelope<T> {
  ok: boolean
  data?: T
  error?: string
}

export async function apiCall<T = unknown>(method: string, ...args: unknown[]): Promise<T> {
  let res: Response
  try {
    res = await fetch(`/api/${method}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ args }),
    })
  } catch (err) {
    throw new Error(`无法连接后端服务：${String(err)}`)
  }
  let json: ApiEnvelope<T>
  try {
    json = (await res.json()) as ApiEnvelope<T>
  } catch {
    throw new Error(`后端返回异常（HTTP ${res.status}）`)
  }
  if (!json.ok) throw new Error(json.error || '调用失败')
  return json.data as T
}
