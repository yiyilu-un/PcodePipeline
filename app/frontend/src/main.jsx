import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, Navigate, NavLink, Outlet, RouterProvider } from 'react-router-dom'
import Bdt2Page from './pages/Bdt2Page'
import CodCountryPage from './pages/CodCountryPage'
import CodPage from './pages/CodPage'
import HpcPage from './pages/HpcPage'
import LocationDetailPage from './pages/LocationDetailPage'
import LocationsPage from './pages/LocationsPage'
import RunDetailPage from './pages/RunDetailPage'
import RunsPage from './pages/RunsPage'
import TemplateVersionsPage from './pages/TemplateVersionsPage'
import './styles.css'

const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 60_000, retry: 1 } } })

function Layout() {
  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">COD P-code pipeline</span>
        <nav>
          <NavLink to="/runs">Runs</NavLink>
          <NavLink to="/locations">Locations</NavLink>
          <NavLink to="/templates">Templates</NavLink>
          <NavLink to="/hpc">HPC</NavLink>
          <NavLink to="/bdt2">BDT2 severity</NavLink>
          <NavLink to="/cod">COD versions</NavLink>
          <span className="nav-soon" title="Phase 3">Review queue</span>
        </nav>
      </header>
      <main><Outlet /></main>
    </div>
  )
}

const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { index: true, element: <Navigate to="/runs" replace /> },
      { path: 'runs', element: <RunsPage /> },
      { path: 'runs/:runId', element: <RunDetailPage /> },
      { path: 'locations', element: <LocationsPage /> },
      { path: 'locations/:id', element: <LocationDetailPage /> },
      { path: 'templates', element: <TemplateVersionsPage /> },
      { path: 'hpc', element: <HpcPage /> },
      { path: 'bdt2', element: <Bdt2Page /> },
      { path: 'cod', element: <CodPage /> },
      { path: 'cod/:iso3', element: <CodCountryPage /> },
    ],
  },
])

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
)
