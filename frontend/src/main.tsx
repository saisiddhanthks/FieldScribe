import React, { lazy, ReactNode, Suspense } from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter, HashRouter, Link, Navigate, Route, Routes } from 'react-router-dom'
import { ShieldOff } from 'lucide-react'
import './index.css'
import { Shell } from './components/Shell'
import { ToastHost } from './components/ui'
import { AuthGate, useAuth } from './components/Auth'
import { NAV, visible, type Role } from './lib/nav'
import { CommandHost } from './components/Command'
import { Spinner } from './components/ui'
import { PHONE } from './lib/audio'

const Router = PHONE ? HashRouter : BrowserRouter      // inside the phone app there is no server to answer deep links

const Command = lazy(() => import('./pages/Command'))
const Capture = lazy(() => import('./pages/Capture'))
const Incidents = lazy(() => import('./pages/Incidents'))
const IncidentDetail = lazy(() => import('./pages/IncidentDetail'))
const Handover = lazy(() => import('./pages/Handover'))
const Audit = lazy(() => import('./pages/Audit'))
const Lab = lazy(() => import('./pages/Lab'))
const Lexicon = lazy(() => import('./pages/Lexicon'))
const Device = lazy(() => import('./pages/Device'))
const Copilot = lazy(() => import('./pages/Copilot'))
const Settings = lazy(() => import('./pages/Settings'))
const Mci = lazy(() => import('./pages/Mci'))
const Shift = lazy(() => import('./pages/Shift'))

/** Each role lands on its own panel: supervisor on the fleet, crew on their shift, ED on inbound patients. */
function Home() {
  const { user, authOn } = useAuth()
  if (!authOn || !user || user.role === 'admin') return <Guard path="/"><Command /></Guard>
  return <Navigate to={user.home || (user.role === 'ed' ? '/handover' : '/shift')} replace />
}

/** Page-level access control in the UI. The server enforces the same rights on every request. */
function Guard({ path, children }: { path: string; children: ReactNode }) {
  const { user, can, authOn } = useAuth()
  const items = NAV.filter(n => n.to === path)
  const ok = !items.length || items.some(n => visible(n, user?.role as Role, can, authOn))
  if (ok) return <>{children}</>
  return (
    <div className="h-[60vh] flex items-center justify-center">
      <div className="panel p-6 max-w-md text-center">
        <ShieldOff size={36} className="mx-auto text-warn mb-2" />
        <div className="font-num text-[26px] font-semibold">Not part of your panel</div>
        <p className="text-dim mt-1.5 text-[14px]">Your role ({user?.role === 'emt' ? 'ambulance crew' : user?.role === 'ed' ? 'emergency department' : user?.role}) can’t open this page.
          The server refuses its data too, so nothing is hidden behind it.</p>
        <Link to="/" className="btn-pri mt-4 inline-flex">Go to my panel</Link>
      </div>
    </div>
  )
}

// Installable app: keep the browser's install prompt so Settings and the command bar can offer it
window.addEventListener('beforeinstallprompt', (e: any) => {
  e.preventDefault()
  ;(window as any).__fsInstallReady = true
  ;(window as any).__fsInstall = async () => { e.prompt(); await e.userChoice; (window as any).__fsInstallReady = false; window.dispatchEvent(new Event('fs:installable')) }
  window.dispatchEvent(new Event('fs:installable'))
})
if (!PHONE && 'serviceWorker' in navigator && location.protocol !== 'file:' && !(import.meta as any).env?.DEV) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}))
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <Router>
      <ToastHost>
        <AuthGate>
        <CommandHost>
        <Shell>
          <Suspense fallback={<div className="h-[60vh] flex items-center justify-center text-dim gap-2"><Spinner />Loading…</div>}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/shift" element={<Guard path="/shift"><Shift /></Guard>} />
            <Route path="/capture" element={<Guard path="/capture"><Capture /></Guard>} />
            <Route path="/copilot" element={<Guard path="/copilot"><Copilot /></Guard>} />
            <Route path="/incidents" element={<Guard path="/incidents"><Incidents /></Guard>} />
            <Route path="/incidents/:id" element={<Guard path="/incidents"><IncidentDetail /></Guard>} />
            <Route path="/handover" element={<Guard path="/handover"><Handover /></Guard>} />
            <Route path="/audit" element={<Guard path="/audit"><Audit /></Guard>} />
            <Route path="/lab" element={<Guard path="/lab"><Lab /></Guard>} />
            <Route path="/lexicon" element={<Guard path="/lexicon"><Lexicon /></Guard>} />
            <Route path="/device" element={<Guard path="/device"><Device /></Guard>} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/mci" element={<Guard path="/mci"><Mci /></Guard>} />
            <Route path="*" element={<Home />} />
          </Routes>
          </Suspense>
        </Shell>
        </CommandHost>
        </AuthGate>
      </ToastHost>
    </Router>
  </React.StrictMode>,
)
