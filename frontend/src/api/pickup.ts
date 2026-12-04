import { fetchJson, postJson } from './client'

/** 可提库存筛选与预核回执的接口封装。 */

export type PickupVoucher = {
  凭据编号: string
  快照编号: string
  批次编号: string
  药材品种: string
  检测标准: string
  报告编号: string
  报告样本: string
  覆盖样本: string[]
  可提数量: number
  状态: string
  采购单号: string
  失效原因: string
  创建时间: string
}

export type PickupReceipt = {
  回执编号: string
  凭据编号: string
  快照编号: string
  采购单号: string
  批次编号: string
  锁定数量: number
  状态: string
  签发时间: string
  解除原因: string
  证据: Record<string, string | number>
}

export type PickupMessage = {
  消息编号: string
  类型: string
  采购单号: string
  回执编号: string
  凭据编号: string
  批次编号: string
  样本编号: string
  内容: string
  状态: string
  创建时间: string
  送达时间: string
}

export type CandidatePage = {
  快照编号: string
  总数: number
  page: number
  size: number
  items: PickupVoucher[]
  结果依据: string
}

export type ReopenItem = PickupVoucher & {
  当前有效: boolean
  失效说明: string
  当前可提数量: number
}

export type ReopenResult = {
  快照编号: string
  创建时间: string
  筛选条件: Record<string, string>
  原选凭据: string
  候选: ReopenItem[]
  说明: string
}

export type OrderContext = {
  采购单号: string
  订单状态: string
  药材品种: string
  订购数量: number | string
  关联仓储批次: string
  关联提货凭据: string
  核验状态: string
  回执证据: Record<string, string | number> | null
  凭据: PickupVoucher | null
  回执: PickupReceipt | null
  快照编号: string
  消息: PickupMessage[]
}

export type ReceiptResult = {
  ok: boolean
  message: string
  回执: PickupReceipt | null
}

export function createSearch(
  filters: Record<string, string>,
  size: number,
): Promise<CandidatePage> {
  return postJson('/api/pickup/searches', { filters, size })
}

export function listCandidates(
  snapId: string,
  page: number,
  size: number,
): Promise<CandidatePage> {
  return fetchJson(`/api/pickup/searches/${snapId}/candidates?page=${page}&size=${size}`)
}

export function reopenSearch(snapId: string): Promise<ReopenResult> {
  return fetchJson(`/api/pickup/searches/${snapId}/reopen`)
}

export function submitSelection(
  snapId: string,
  voucherId: string,
  orderNo: string,
  quantity: number,
): Promise<ReceiptResult> {
  return postJson(`/api/pickup/searches/${snapId}/selections`, {
    凭据编号: voucherId,
    采购单号: orderNo,
    申请数量: quantity,
  })
}

export function orderContext(orderNo: string): Promise<OrderContext> {
  return fetchJson(`/api/pickup/orders/${orderNo}`)
}

export function reselectBatch(
  orderNo: string,
  snapId: string,
  voucherId: string,
  quantity: number,
): Promise<ReceiptResult> {
  return postJson(`/api/pickup/orders/${orderNo}/reselections`, {
    快照编号: snapId,
    凭据编号: voucherId,
    申请数量: quantity,
  })
}

export function correctSample(
  sampleId: string,
  note: string,
  operator: string,
): Promise<{ ok: boolean; message: string; 汇总: Record<string, string | number> | null }> {
  return postJson(`/api/pickup/samples/${sampleId}/corrections`, {
    更正说明: note,
    负责人: operator,
  })
}

export function deliverMessage(
  messageId: string,
): Promise<{ ok: boolean; message: string }> {
  return postJson(`/api/pickup/messages/${messageId}/delivery`, {})
}
