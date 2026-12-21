import { Route, Routes } from 'react-router-dom'
import { LandingPage } from './landing/LandingPage'
import { PortfolioShell } from './portfolio/PortfolioShell'
import { LoginPage } from './portfolio/LoginPage'
import { PortfolioDashboardPage, PortfolioListPage } from './portfolio/DashboardPage'
import { PortfolioEditorPage } from './portfolio/EditorPage'
import { PortfolioDetailPage } from './portfolio/DetailPage'
import { ComparePage } from './portfolio/ComparePage'
import { RankingPage } from './portfolio/RankingPage'
import { PlannerPage } from './portfolio/PlannerPage'
import { ResearchHome, ResearchPage } from './portfolio/ResearchPage'
import { AlgoBuilder, AlgoCompare, AlgoHome } from './portfolio/AlgoPages'
import { AlgoLibrary } from './portfolio/AlgoLibrary'
import { RequireLogin } from './components/RequireLogin'
import { AlgoStrategyPage } from './portfolio/AlgoStrategyPage'
import { AppShell } from './components/layout/AppShell'
import { HomePage } from './pages/HomePage'
import { DashboardPage } from './pages/DashboardPage'
import { CompanyIntelligencePage } from './pages/CompanyIntelligencePage'
import { CompanyDetailPage } from './pages/CompanyDetailPage'
import { CompanyFinancialsPage } from './pages/CompanyFinancialsPage'
import { CompanyAnalysisPage } from './pages/CompanyAnalysisPage'
import { CompanyCompsPage } from './pages/CompanyCompsPage'
import { CompanyValuationPage } from './pages/CompanyValuationPage'
import { TargetScreeningPage } from './pages/TargetScreeningPage'
import { SynergySimulatorPage } from './pages/SynergySimulatorPage'
import { DealModelingPage } from './pages/DealModelingPage'
import { DealsListPage } from './pages/DealsListPage'
import { DealScenariosPage } from './pages/DealScenariosPage'
import { DealSynergiesPage } from './pages/DealSynergiesPage'
import { DocumentCenterPage } from './pages/DocumentCenterPage'
import { DocumentViewerPage } from './pages/DocumentViewerPage'
import { DueDiligencePage } from './pages/DueDiligencePage'
import { DealAnalystPage } from './pages/DealAnalystPage'
import { DealMemoPage } from './pages/DealMemoPage'
import { ManagementCallPage } from './pages/ManagementCallPage'
import { IcMaterialsPage } from './pages/IcMaterialsPage'
import { DealRoomListPage } from './pages/DealRoomListPage'
import { CreateDealPage } from './pages/CreateDealPage'
import { DealWorkspacePage } from './pages/DealWorkspacePage'

function App() {
  return (
    <Routes>
      {/* Public entry page: outside the app shell so the workspace chrome never appears on it. */}
      <Route path="/" element={<LandingPage />} />
      <Route path="/login" element={<LoginPage />} />
      {/* Portfolio AI: standalone module with its own shell. */}
      <Route path="/portfolio" element={<PortfolioShell />}>
        <Route index element={<PortfolioDashboardPage />} />
        <Route path="list" element={<PortfolioListPage />} />
        <Route path="new" element={<PortfolioEditorPage />} />
        <Route path="compare" element={<ComparePage />} />
        <Route path="ranking" element={<RankingPage />} />
        <Route path="research" element={<ResearchHome />} />
        <Route path="algo" element={<AlgoHome />} />
        <Route path="algo/new" element={<AlgoBuilder />} />
        <Route path="algo/compare" element={<AlgoCompare />} />
        <Route path="algo/library" element={<AlgoLibrary />} />
        <Route path="algo/:id" element={<AlgoStrategyPage />} />
        <Route path="research/:symbol" element={<ResearchPage />} />
        <Route path="planner" element={<PlannerPage />} />
        <Route path="alerts" element={<PlannerPage alertsOnly />} />
        <Route path=":id" element={<PortfolioDetailPage />} />
        <Route path=":id/edit" element={<PortfolioEditorPage />} />
      </Route>
      <Route element={<RequireLogin><AppShell /></RequireLogin>}>
        <Route path="/legacy-home" element={<HomePage />} />
        <Route path="/dashboard" element={<DashboardPage />} />

        <Route path="/screening" element={<TargetScreeningPage />} />
        <Route path="/companies" element={<CompanyIntelligencePage />} />
        <Route path="/companies/:companyId" element={<CompanyDetailPage />} />
        <Route path="/companies/:companyId/financials" element={<CompanyFinancialsPage />} />
        <Route path="/companies/:companyId/analysis" element={<CompanyAnalysisPage />} />
        <Route path="/companies/:companyId/comps" element={<CompanyCompsPage />} />
        <Route path="/companies/:companyId/valuation" element={<CompanyValuationPage />} />
        <Route path="/companies/:companyId/documents" element={<DocumentCenterPage />} />
        <Route path="/companies/:companyId/documents/:documentId" element={<DocumentViewerPage />} />
        <Route path="/documents/:documentId" element={<DocumentViewerPage />} />
        <Route path="/companies/:companyId/due-diligence" element={<DueDiligencePage />} />
        <Route path="/companies/:companyId/deal-analyst" element={<DealAnalystPage />} />
        <Route path="/companies/:companyId/deal-analyst/memo" element={<DealMemoPage />} />
        <Route path="/companies/:companyId/deal-analyst/management-call" element={<ManagementCallPage />} />
        <Route path="/companies/:companyId/deal-analyst/ic-materials" element={<IcMaterialsPage />} />

        <Route path="/synergy" element={<SynergySimulatorPage />} />
        <Route path="/deal-modeling" element={<DealModelingPage />} />

        <Route path="/deals" element={<DealsListPage />} />
        <Route path="/deals/new" element={<DealModelingPage />} />
        <Route path="/deals/:dealId/scenarios" element={<DealScenariosPage />} />
        <Route path="/deals/:dealId/synergies" element={<DealSynergiesPage />} />

        <Route path="/deal-room" element={<DealRoomListPage />} />
        <Route path="/deal-room/new" element={<CreateDealPage />} />
        <Route path="/deal-room/:dealId" element={<DealWorkspacePage />} />
        <Route path="/deal-room/:dealId/deal-analyst" element={<DealAnalystPage />} />
        <Route path="/deal-room/:dealId/memo" element={<DealMemoPage />} />
        <Route path="/deal-room/:dealId/management-call" element={<ManagementCallPage />} />
        <Route path="/deal-room/:dealId/ic-materials" element={<IcMaterialsPage />} />
      </Route>
    </Routes>
  )
}

export default App
