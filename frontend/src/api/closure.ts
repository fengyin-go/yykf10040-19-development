/** 止水节点-闭水证据查找与凭号核销接口封装。 */
import { request } from './client'
import type { EntryRow } from '@/data/types'

export interface ClosureVersion {
  id: number
  区段: string
  轮次: number
  轮次名称: string
  证据号: string
  结论: string
  记录类型: string
  版本: number
  状态: string
  检测日期: string
  登记人: string
  闭水结果: string
  备注: string
  更正自: number | null
  接续: number | null
  created_at: string
}

export interface ClosureChain extends ClosureVersion {
  chain_key: string
  可核销: boolean
  版本链: ClosureVersion[]
  核销: {
    id: number
    核销键: string
    状态: string
    inspection_id: number
    closure_id: number
    operator: string
    created_at: string
  } | null
  验收单: { id: number; 登记编号: string; status: string; 验收结果: string } | null
}

export interface ClosureSearchResult {
  ok: boolean
  items: ClosureChain[]
  total: number
  query: { section: string | null; round: number | null; evidence: string | null }
  message?: string
  code?: string
}

export interface ClosureMutationResult {
  ok: boolean
  message: string
  code?: string
  record?: ClosureVersion
  previous?: ClosureVersion
  todo?: EntryRow
}

export interface WriteoffRow {
  id: number
  核销键: string
  区段: string
  轮次: number
  轮次名称: string
  证据号: string
  状态: string
  inspection_id: number
  application_id: number
  closure_id: number
  chain_key: string
  chain_ids: number[]
  来源快照: ClosureVersion
  operator: string
  remark: string
  created_at: string
  验收单状态?: string
  验收单编号?: string
}

export interface AcceptClosurePayload {
  section: string
  round: string | number
  evidence_no?: string
  closure_id?: number
  application_id?: number
  operator?: string
  remark?: string
}

export interface AcceptClosureResult {
  ok: boolean
  message: string
  duplicate?: boolean
  code?: string
  writeoff?: WriteoffRow
  inspection?: EntryRow | null
  source?: ClosureVersion
  todo?: EntryRow | null
  retest_candidates?: ClosureVersion[]
  head?: ClosureVersion
}

async function readJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  return (await response.json()) as T
}

export function searchClosures(params: {
  section?: string
  round?: string
  evidence?: string
  includeInvalid?: boolean
}): Promise<ClosureSearchResult> {
  const query = new URLSearchParams()
  if (params.section) query.set('section', params.section)
  if (params.round) query.set('round', params.round)
  if (params.evidence) query.set('evidence', params.evidence)
  if (params.includeInvalid) query.set('include_invalid', 'true')
  const qs = query.toString()
  return readJson<ClosureSearchResult>(`/api/water_stop/closures${qs ? `?${qs}` : ''}`)
}

export function registerClosure(values: Record<string, string>, operator?: string): Promise<ClosureMutationResult> {
  return readJson<ClosureMutationResult>('/api/water_stop/closures', {
    method: 'POST',
    body: JSON.stringify({ values, operator }),
  })
}

export function correctClosure(
  closureId: number,
  values: Record<string, string>,
  operator?: string,
): Promise<ClosureMutationResult> {
  return readJson<ClosureMutationResult>(`/api/water_stop/closures/${closureId}/correct`, {
    method: 'POST',
    body: JSON.stringify({ values, operator }),
  })
}

export function registerRetest(
  closureId: number,
  values: Record<string, string>,
  operator?: string,
): Promise<ClosureMutationResult> {
  return readJson<ClosureMutationResult>(`/api/water_stop/closures/${closureId}/retest`, {
    method: 'POST',
    body: JSON.stringify({ values, operator }),
  })
}

export function listWriteoffs(): Promise<{ ok: boolean; items: WriteoffRow[]; total: number }> {
  return readJson(`/api/water_stop/writeoffs`)
}

export function acceptClosure(payload: AcceptClosurePayload): Promise<AcceptClosureResult> {
  return readJson<AcceptClosureResult>('/api/water_stop/acceptance', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}
