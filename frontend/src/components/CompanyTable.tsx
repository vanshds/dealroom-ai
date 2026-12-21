import { Link } from 'react-router-dom'
import type { Company } from '../types/company'

interface CompanyTableProps {
  companies: Company[]
  /** Appended after `/companies/:id` - lets callers send the user straight
   * into a specific company-scoped section (e.g. "/financials") instead of
   * the plain company detail page. */
  linkSuffix?: string
}

export function CompanyTable({ companies, linkSuffix = '' }: CompanyTableProps) {
  return (
    <table className="company-table">
      <caption>Company results</caption>
      <thead>
        <tr>
          <th scope="col">Company</th>
          <th scope="col">Ticker</th>
          <th scope="col">Exchange</th>
          <th scope="col">Country</th>
          <th scope="col">Sector</th>
          <th scope="col">Industry</th>
          <th scope="col">Status</th>
          <th scope="col">Actions</th>
        </tr>
      </thead>
      <tbody>
        {companies.map((company) => (
          <tr key={company.id}>
            <td>
              <Link to={`/companies/${company.id}${linkSuffix}`} className="company-name-link">
                {company.legal_name}
              </Link>
            </td>
            <td>{company.ticker ?? '—'}</td>
            <td>{company.exchange ?? '—'}</td>
            <td>{company.country}</td>
            <td>{company.sector ?? '—'}</td>
            <td>{company.industry ?? '—'}</td>
            <td>
              <span className={`status-badge ${company.is_public ? 'status-public' : 'status-private'}`}>
                {company.is_public ? 'Public' : 'Private'}
              </span>
            </td>
            <td>
              <Link to={`/deal-room/new?targetCompanyId=${company.id}`} className="create-deal-link">
                Create Deal
              </Link>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
