import type { SynergyItemInput, SynergySimulationResult } from '../../types/synergy'
import { postJson } from './client'

export async function simulateSynergies(
  items: SynergyItemInput[],
  projectionYears: number,
): Promise<SynergySimulationResult> {
  return postJson('/api/v1/synergy/simulate', { items, projection_years: projectionYears })
}
