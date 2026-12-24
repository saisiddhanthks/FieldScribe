import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Search } from 'lucide-react'
import { api, fmtDT, STATUS_LABEL } from '../lib/api'
import { Panel, Spinner, Status, Triage, useFetch } from '../components/ui'
import { useAuth } from '../components/Auth'

const RANK: Record<string, number> = { RED: 0, YELLOW: 1, GREEN: 2 }

export default function Incidents() {
  const { data } = useFetch(api.incidents, [], 8000)
  const { user } = useAuth()
  const title = user?.role === 'emt' ? 'My incidents' : user?.role === 'ed' ? 'Patients' : 'Incidents'
  const sub = user?.role === 'emt' ? 'Patients you crewed, most serious first. Other crews’ patients are not shown.'
    : user?.role === 'ed' ? `Patients coming to or received at ${user.hospital || 'your hospital'}.` : 'Every electronic patient care record on this device, most serious first.'
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const [st, setSt] = useState('all')
  const [tr, setTr] = useState('all')
  const rows = useMemo(() => (data || []).filter((i: any) =>
    (st === 'all' || i.status === st) &&
    (tr === 'all' || (i.severity?.shown || 'NONE') === tr) &&
    (!q || [i.dispatch_id, i.vehicle, i.complaint, i.place, i.crew].join(' ').toLowerCase().includes(q.toLowerCase()))).sort((a: any, b: any) => Number(a.status === 'handed_over') - Number(b.status === 'handed_over') || (RANK[a.severity?.shown] ?? 3) - (RANK[b.severity?.shown] ?? 3) || String(b.created_at).localeCompare(a.created_at)), [data, q, st, tr])
  return (
    <div className="max-w-[1600px] mx-auto space-y-4">
      <div>
        <h1 className="font-num text-[34px] font-semibold leading-none">{title}</h1>
        <p className="text-dim mt-1.5">{sub}</p>
      </div>
      <Panel title={`${rows.length} incidents`} actions={
        <div className="flex flex-wrap justify-end gap-2">
          <div className="relative"><Search size={15} className="absolute left-2.5 top-2.5 text-faint" />
            <input className="input pl-8 w-64" placeholder="Search dispatch, vehicle, complaint" value={q} onChange={e => setQ(e.target.value)} /></div>
          <select className="input w-40" value={tr} onChange={e => setTr(e.target.value)} aria-label="Seriousness">
            <option value="all">Any seriousness</option><option value="RED">Red · critical</option><option value="YELLOW">Yellow · serious</option><option value="GREEN">Green · stable</option><option value="NONE">Not assessed</option>
          </select>
          <select className="input w-40" value={st} onChange={e => setSt(e.target.value)}>
            <option value="all">All statuses</option>{Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>}>
        {!data ? <div className="py-10 flex justify-center"><Spinner /></div> : !rows.length ? <p className="text-dim py-8 text-center">No patients here yet.</p> : (
          <div className="overflow-x-auto -mx-4">
            <table className="tbl w-full min-w-[900px]">
              <thead><tr><th>Dispatch</th><th>Triage</th><th>Complaint</th><th>Scene</th><th>Crew</th><th>Destination</th><th>Doses</th><th>Flags</th><th>Status</th></tr></thead>
              <tbody>
                {rows.map((i: any) => (
                  <tr key={i.id} className="cursor-pointer" onClick={() => nav(`/incidents/${i.id}`)}>
                    <td><Link to={`/incidents/${i.id}`} className="font-medium hover:text-spo2">{i.dispatch_id}</Link><div className="text-[12px] text-faint">{fmtDT(i.created_at)} · {i.vehicle}</div></td>
                    <td><Triage t={i.triage} sev={i.severity} />{i.severity?.reasons?.[0] && <div className="text-[12px] text-faint mt-1 max-w-[220px] truncate" title={i.severity.reasons.join('; ')}>{i.severity.reasons[0]}</div>}</td>
                    <td>{i.complaint || <span className="text-faint">Pending</span>}<div className="text-[12px] text-faint">{i.patient?.age != null ? `${i.patient.age} y ${i.patient.sex || ''}` : ''}</div></td>
                    <td className="text-dim">{i.place}</td>
                    <td className="text-dim">{i.crew}</td>
                    <td className="text-dim">{i.destination || '—'}</td>
                    <td className="num text-[16px]">{i.counts.meds}<span className="text-faint"> / {i.counts.procs}</span></td>
                    <td className="num text-[16px]" style={{ color: i.counts.flagged ? '#ffa733' : '#55626b' }}>{i.counts.flagged}</td>
                    <td><Status s={i.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  )
}
