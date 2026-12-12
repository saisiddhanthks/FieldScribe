import { Siren, Activity, Mic, Bot, Ambulance, Hospital, ShieldCheck, FlaskConical, BookOpen, RadioTower, Settings as Cog, Gauge } from 'lucide-react'

export type Role = 'emt' | 'ed' | 'admin'
export type NavItem = {
  to: string; label: string; icon: any; end?: boolean; key: string; hint: string
  /** right the server checks for this page's data; the page is hidden (and guarded) without it */
  right?: string
  /** only these roles see the page in their panel */
  roles?: Role[]
  /** a role sees the page under its own name */
  labels?: Partial<Record<Role, string>>
  hints?: Partial<Record<Role, string>>
}

/** Sidebar groups. `key` is the second key of the "g then x" shortcut. Each role gets its own panel:
 *  crew - their shift, capture, Copilot, their incidents; ED - inbound patients for their hospital;
 *  supervisor - the whole fleet, model lab and device. */
export const NAV_GROUPS: { title: string; titles?: Partial<Record<Role, string>>; items: NavItem[] }[] = [
  {
    title: 'On the road', titles: { ed: 'Emergency department' },
    items: [
      { to: '/', label: 'Command centre', icon: Activity, end: true, key: 'h', hint: 'Live fleet, map, timers and alerts', right: 'fleet', roles: ['admin'] },
      { to: '/shift', label: 'My shift', icon: Gauge, key: 'h', hint: 'Your patients, what is due, your voice ID', roles: ['emt'] },
      { to: '/handover', label: 'Inbound patients', icon: Hospital, key: 'e', hint: 'Units coming to your hospital, readiness, accept', right: 'handover', roles: ['ed'] },
      { to: '/capture', label: 'Capture', icon: Mic, right: 'capture', key: 'c', hint: 'Speak or type care, review, sign' },
      { to: '/copilot', label: 'Copilot', icon: Bot, key: 'a', hint: 'First-aid guidance that logs care', right: 'copilot_read',
        hints: { ed: 'Ask about an inbound patient (read-only)' } },
      { to: '/mci', label: 'Mass casualty', icon: Siren, key: 'x', hint: 'START triage tags and a live casualty board', right: 'mci' },
    ],
  },
  {
    title: 'Records', titles: { admin: 'Hospital' },
    items: [
      { to: '/incidents', label: 'Incidents', icon: Ambulance, key: 'i', hint: 'Every patient record on this device', right: 'read',
        labels: { emt: 'My incidents', ed: 'Patients' }, hints: { emt: 'Patients you crewed', ed: 'Coming to or received at your hospital' } },
      { to: '/handover', label: 'ED handover', icon: Hospital, key: 'e', hint: 'Inbound units, readiness, accept', right: 'handover', roles: ['admin'] },
    ],
  },
  {
    title: 'Records & safety',
    items: [
      { to: '/audit', label: 'Audit ledger', icon: ShieldCheck, key: 'l', hint: 'Signed, hash-chained history', right: 'ledger' },
      { to: '/lab', label: 'Model lab', icon: FlaskConical, key: 'm', hint: 'Accuracy of speech, extraction and voice ID', right: 'lab' },
      { to: '/lexicon', label: 'Drug lexicon', icon: BookOpen, key: 'd', hint: 'Drugs, doses and spoken aliases', right: 'read' },
    ],
  },
  {
    title: 'System',
    items: [
      { to: '/device', label: 'Sync & device', icon: RadioTower, key: 's', hint: 'Queue, hub, database, keys', right: 'device' },
      { to: '/settings', label: 'Settings', icon: Cog, key: 'p', hint: 'PIN, voice ID, microphone, preferences' },
    ],
  },
]

export const NAV: NavItem[] = NAV_GROUPS.flatMap(g => g.items)

export function visible(n: NavItem, role: Role | undefined, can: (r: string) => boolean, authOn = true): boolean {
  if (!authOn) return !n.roles || n.roles.includes('admin')
  if (n.roles && (!role || !n.roles.includes(role))) return false
  return !n.right || can(n.right)
}

export function navFor(role: Role | undefined, can: (r: string) => boolean, authOn = true) {
  return NAV_GROUPS.map(g => ({ title: (role && g.titles?.[role]) || g.title, items: g.items.filter(n => visible(n, role, can, authOn)) }))
    .filter(g => g.items.length)
}

export const labelOf = (n: NavItem, role?: Role) => (role && n.labels?.[role]) || n.label
export const hintOf = (n: NavItem, role?: Role) => (role && n.hints?.[role]) || n.hint

export function pageFor(path: string, role?: Role, can: (r: string) => boolean = () => true, authOn = true): NavItem | undefined {
  const mine = NAV.filter(n => visible(n, role, can, authOn))
  if (path.startsWith('/incidents/')) return mine.find(n => n.to === '/incidents')
  return mine.find(n => (n.end ? path === n.to : path.startsWith(n.to))) || mine[0]
}
