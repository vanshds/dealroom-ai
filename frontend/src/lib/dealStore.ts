// Local deal-draft persistence (M9.9/9.10/9.11) - predates the persistent
// backend Deal entity (app.models.deal.Deal, see /deal-room and
// lib/api/deals.ts's createDeal/getDealOverview/etc). Kept as-is for the
// legacy /deals calculator flow: a "deal" here is a frontend-only saved set
// of scenario inputs (buyer/target/terms), stored in localStorage purely so
// the user doesn't have to retype them between this flow's own overview,
// scenarios, and synergies pages. Every number shown is still computed by
// calling the real backend calculator each time - this store never
// calculates anything itself. New work should use the real Deal Room
// (/deal-room) instead, which persists scenarios, documents, and AI
// outputs server-side.

import type { DealScenarioInput, DealScenarioResult } from '../types/dealScenario'
import type { SynergyItemInput } from '../types/synergy'

export interface DealDraft {
  id: string
  name: string
  createdAt: string
  inputs: DealScenarioInput
  lastResult?: DealScenarioResult
  synergyItems?: SynergyItemInput[]
  synergyProjectionYears?: number
}

const STORAGE_KEY = 'dealroom.deals.v1'

function readAll(): DealDraft[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as DealDraft[]) : []
  } catch {
    return []
  }
}

function writeAll(deals: DealDraft[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(deals))
  } catch {
    // localStorage unavailable (private browsing, quota) - deal drafts just won't persist.
  }
}

export function listDeals(): DealDraft[] {
  return readAll().sort((a, b) => b.createdAt.localeCompare(a.createdAt))
}

export function getDeal(id: string): DealDraft | undefined {
  return readAll().find((d) => d.id === id)
}

export function createDeal(name: string, inputs: DealScenarioInput, result?: DealScenarioResult): DealDraft {
  const draft: DealDraft = { id: crypto.randomUUID(), name, createdAt: new Date().toISOString(), inputs, lastResult: result }
  writeAll([...readAll(), draft])
  return draft
}

export function updateDeal(id: string, patch: Partial<DealDraft>): DealDraft | undefined {
  const deals = readAll()
  const index = deals.findIndex((d) => d.id === id)
  if (index === -1) return undefined
  deals[index] = { ...deals[index], ...patch }
  writeAll(deals)
  return deals[index]
}

export function deleteDeal(id: string): void {
  writeAll(readAll().filter((d) => d.id !== id))
}
