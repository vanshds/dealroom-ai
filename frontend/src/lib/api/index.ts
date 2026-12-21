// Centralized API client, organized by domain (M9.21). Import from
// '../lib/api' (this file) rather than scattering fetch() calls in
// components - each domain's methods live in their own module here.

export { ApiError } from './client'
export * from './companies'
export * from './financials'
export * from './valuation'
export * from './deals'
export * from './synergies'
export * from './documents'
export * from './dueDiligence'
export * from './dealAnalyst'
export * from './marketData'
