import { useCallback, useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api, ApiError, setCsrf } from './api'
import EvidenceView from './EvidenceView'
import ModelSettings from './ModelSettings'
import type { EvidenceSnapshot } from './EvidenceView'
import type { Assessment, Connection, DailyRecord, Plan, PlanItem, Session, Settings } from './types'

function Icon({ name, size = 20 }: { name: string; size?: number }) {
  const paths: Record<string, ReactNode> = {
    leaf: <><path d="M20 4C11 2 3 8 5 15c2 7 15 5 15-11Z"/><path d="m4 21 11-11"/></>,
    overview: <><rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/></>,
    activity: <path d="M2 12h4l3-8 6 16 3-8h4"/>,
    calendar: <><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M16 3v4M8 3v4M3 11h18m-12 5 2 2 4-4"/></>,
    settings: <><path d="M12 3v3m0 12v3M3 12h3m12 0h3M5.6 5.6l2.1 2.1m8.6 8.6 2.1 2.1m0-12.8-2.1 2.1m-8.6 8.6-2.1 2.1"/><circle cx="12" cy="12" r="5"/></>,
    arrow: <path d="M5 12h14m-6-6 6 6-6 6"/>,
    check: <path d="m5 12 4 4L19 6"/>,
    shield: <><path d="m12 3 8 4v6c0 4-8 8-8 8s-8-4-8-8V7l8-4Z"/><path d="m8 12 3 3 5-5"/></>,
    clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
    moon: <path d="M21 13A9 9 0 0 1 11 3a9 9 0 1 0 10 10Z"/>,
    refresh: <><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.5 7a8 8 0 0 1 13-2L20 7M4 17l1.5 2a8 8 0 0 0 13-2"/></>,
  }
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name] ?? paths.leaf}</svg>
}

function defaultSettings(): Settings {
  return {
    adult_confirmed: false, safety: 'unsure', willing: false, duration_minutes: 5,
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, model_consent: false,
    availability: [1, 2, 3].map(offset => {
      const date = new Date(); date.setDate(date.getDate() + offset)
      return { date: `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`, start: '', end: '' }
    }),
  }
}
function pretty(value: string) { return value.replaceAll('_', ' ').replace(/^\w/, char => char.toUpperCase()) }
function dateLabel(value: string) {
  return new Date(`${value.slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric', weekday: 'short' })
}
function relativeTime(value?: string | null) {
  if (!value) return 'Never retrieved'
  const minutes = Math.round((Date.now() - new Date(value).getTime()) / 60000)
  if (minutes < 2) return 'Just now'
  if (minutes < 60) return `${minutes} min ago`
  if (minutes < 1440) return `${Math.round(minutes / 60)} hr ago`
  return new Date(value).toLocaleString()
}
function itemTime(item: PlanItem) { return (item.start ?? item.start_local ?? item.starts_at ?? item.start_utc ?? '').replace('T', ' · ').slice(0, 22) }
function number(value: unknown) { return typeof value === 'number' ? value.toLocaleString(undefined, { maximumFractionDigits: 1 }) : '—' }

export default function App() {
  const [session, setSession] = useState<Session | null>(null)
  const [connection, setConnection] = useState<Connection | null>(null)
  const [records, setRecords] = useState<DailyRecord[]>([])
  const [assessment, setAssessment] = useState<Assessment | null>(null)
  const [plan, setPlan] = useState<Plan | null>(null)
  const [settings, setSettings] = useState<Settings>(defaultSettings)
  const [screen, setScreen] = useState('overview')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [adult, setAdult] = useState(false)
  const [evidence, setEvidence] = useState<EvidenceSnapshot | null>(null)
  const [showRecords, setShowRecords] = useState(false)
  const [deleteConfirmation, setDeleteConfirmation] = useState('')

  const restore = useCallback(async (next: Session) => {
    setSession(next); setCsrf(next.csrf_token)
    if (!next.authenticated) { setRecords([]); setConnection(null); setAssessment(null); setPlan(null); return }
    const defaults = defaultSettings()
    setSettings({ ...defaults, ...next.user?.settings, availability: next.user?.settings?.availability?.length ? next.user.settings.availability : defaults.availability })
    const [conn, data, current] = await Promise.all([
      api<Connection>('/connection'),
      api<{ records: DailyRecord[] }>('/records'),
      api<{ plan: Plan | null }>('/plans/current'),
    ])
    setConnection(conn); setRecords(data.records); setPlan(current.plan)
    const saved = sessionStorage.getItem(`wellahead-assessment-${next.user?.id}`)
    if (saved) {
      try { setAssessment(await api<Assessment>(`/assessments/${encodeURIComponent(saved)}`)) }
      catch { sessionStorage.removeItem(`wellahead-assessment-${next.user?.id}`); setAssessment(null) }
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    api<Session>('/session').then(next => { if (!cancelled) void restore(next).catch(err => setError(err.message)) }).catch(err => { if (!cancelled) { setError(err.message); setSession({ authenticated: false, mode: 'live' }) } })
    return () => { cancelled = true }
  }, [restore])

  async function perform(label: string, task: () => Promise<void>) {
    setBusy(label); setError(''); setNotice('')
    try { await task() }
    catch (err) {
      setError(err instanceof Error ? err.message : 'Please try again.')
      if (err instanceof ApiError && err.code === 'STALE_REVISION') setNotice('Your context changed. Review your activity again to create a current draft.')
    } finally { setBusy('') }
  }
  function remember(next: Assessment) {
    setAssessment(next)
    if (session?.user) sessionStorage.setItem(`wellahead-assessment-${session.user.id}`, next.id)
  }
  async function openDemo(profile: string) {
    await perform('Opening fictional profile', async () => {
      const next = await api<Session>('/demo/session', 'POST', { profile, adult_confirmed: true })
      setAssessment(null); setEvidence(null); setScreen('overview'); await restore(next)
    })
  }
  async function review() {
    await perform('Reviewing recorded activity', async () => {
      remember(await api<Assessment>('/assessments', 'POST', {})); setScreen('review')
    })
  }
  async function saveSettings(event: FormEvent) {
    event.preventDefault()
    await perform('Saving settings', async () => {
      const next = await api<Session>('/settings', 'PATCH', { ...settings, availability: settings.availability.filter(slot => slot.start && slot.end) })
      setSession(next); setCsrf(next.csrf_token)
      setNotice('Settings saved. Review your activity to use this context. Existing drafts will be checked again before approval.')
    })
  }
  async function loadEvidence() {
    if (!assessment) return
    await perform('Opening evidence', async () => {
      const evidenceId = assessment.decision.evidence_ids[0]
      if (evidenceId) setEvidence(await api<EvidenceSnapshot>(`/assessments/${assessment.id}/evidence/${encodeURIComponent(evidenceId)}`))
    })
  }
  const localModel = session?.capabilities?.model_backend === 'ollama' || session?.capabilities?.model_location === 'local'
  const modelLocation = session?.capabilities?.test_model ? 'Test only; no network calls' : localModel ? 'Local Ollama' : session?.capabilities?.model_location === 'external' ? 'External provider' : null
  const synthetic = session?.mode === 'demo' || session?.mode === 'test'
  const stepRecords = records.filter(record => !record.metric || record.metric === 'recorded_steps' || record.metric === 'steps')
  const observed = stepRecords.filter(record => record.value !== null && record.status === 'observed')
  const latest = observed.at(-1)
  const modelFallbackMessage = assessment?.model_metrics?.error_code === 'MODEL_RESOURCE_LIMIT'
    ? 'The local model was not loaded because this computer did not pass the resource check. Activity decisions are paused; recorded history and saved evidence remain available.'
    : assessment?.model_metrics?.error_code === 'MODEL_BUSY'
      ? 'The model is already handling a request. This review was not added to a queue, and no questions or plan offers were generated. You can try the review again.'
      : null
  const modelUnavailable = !!assessment && (assessment.decision_source === 'unavailable' || (!assessment.decision_source && assessment.processing_mode?.startsWith('deterministic')) || ['MODEL_DISABLED', 'MODEL_CONSENT_REQUIRED', 'MODEL_UNAVAILABLE', 'MODEL_POLICY_CHANGED'].includes(assessment.decision.reason_code))
  const modelSetupRequired = assessment?.decision.reason_code === 'MODEL_DISABLED'
  const modelConsentRequired = assessment?.decision.reason_code === 'MODEL_CONSENT_REQUIRED'
  const processingLabel = assessment?.processing_mode === 'fake_model'
    ? 'Scripted test model (no network calls)'
    : modelUnavailable ? 'No model decision available' : assessment?.decision_source === 'model' ? 'Validated model decision' : pretty(assessment?.processing_mode ?? 'model unavailable')
  const comparison = assessment?.comparison
  const reference = comparison?.reference_median ?? (comparison?.reference as Record<string, unknown> | undefined)?.median
  const recent = comparison?.recent_median ?? (comparison?.recent as Record<string, unknown> | undefined)?.median

  return <div className="app-shell">
    <a className="skip-link" href="#main-content">Skip to content</a>
    <aside className="sidebar">
      <a href="#" className="brand" onClick={event => { event.preventDefault(); setScreen('overview') }}><span className="brand-mark"><Icon name="leaf" size={26}/></span>WellAhead<span className="brand-dot">.</span></a>
      <div className="workspace-label">YOUR PERSONAL SPACE</div>
      <nav aria-label="Main navigation">
        {[['overview', 'overview', 'Overview'], ['review', 'activity', 'Activity review'], ['plan', 'calendar', 'My small plan'], ['settings', 'settings', 'Settings']].map(([id, icon, label]) =>
          <button key={id} className={`nav-item ${screen === id ? 'selected' : ''}`} onClick={() => setScreen(id)}><Icon name={icon}/>{label}{screen === id && <span className="nav-indicator"/>}</button>,
        )}
      </nav>
      <div className="sidebar-note"><span className="note-icon"><Icon name="leaf"/></span><strong>A little context.<br/>A manageable next step.</strong><p>Your numbers are one part of the story. You bring the rest.</p></div>
      <div className="privacy-note"><Icon name="shield" size={17}/><span>Local by default.<br/>Your choices stay yours.</span></div>
      <span className="prototype">FEASIBILITY PROTOTYPE · V0.1</span>
    </aside>

    <div className="main-shell">
      <header className="topbar"><div className="breadcrumb">Your wellbeing <span>/</span> {screen === 'overview' ? 'Overview' : screen === 'review' ? 'Activity review' : screen === 'plan' ? 'My small plan' : 'Settings'}</div><div className="topbar-right"><span className="local-dot"/>Local workspace<span className="avatar" aria-label="Personal workspace">W</span></div></header>
      {synthetic && <div className="demo-banner" role="status"><span><span className="demo-pill">DEMO</span><strong>Synthetic demo data</strong> · Fictional records, isolated from real health data.</span>{session.authenticated && <details className="profile-picker"><summary>Switch fictional profile</summary><div><button disabled={!!busy} onClick={event => { event.currentTarget.closest('details')?.removeAttribute('open'); void openDemo('usual') }}>Profile A · usual device wear</button><button disabled={!!busy} onClick={event => { event.currentTarget.closest('details')?.removeAttribute('open'); void openDemo('less') }}>Profile B · less device wear</button></div></details>}</div>}
      <main id="main-content">
        {error && <div className="alert error" role="alert"><strong>We couldn’t complete that.</strong> {error}<button aria-label="Dismiss error" onClick={() => setError('')}>×</button></div>}
        {notice && <div className="alert success" role="status">{notice}</div>}
        {busy && <div className="busy-status" role="status"><span className="spinner"/>{busy}…</div>}
        {!session ? <section className="empty-state"><span className="spinner"/><h1>Opening your workspace</h1><p>Checking your local session.</p></section> : !session.authenticated ? <>
          <div className="page-heading"><div className="eyebrow">A LITTLE CONTEXT GOES A LONG WAY</div><h1>Your activity, in context.</h1><p>Understand your recorded activity, add what numbers miss,<br className="desktop-break"/>and choose a small next step that fits your life.</p></div>
          <section className="welcome-grid">
            <div className="welcome-card"><span className="section-icon"><Icon name="activity" size={26}/></span><h2>Start with your story</h2><p>WellAhead compares recent recorded steps with your earlier history. A couple of targeted questions help us understand what changed.</p><ul className="plain-checks"><li><Icon name="check"/>Inspect the records behind every observation</li><li><Icon name="check"/>Keep control over any suggested plan</li><li><Icon name="check"/>Skip a question whenever you need to</li></ul><p className="muted small">An engineering prototype for adults. It does not provide medical advice, diagnosis, or treatment.</p></div>
            <div className="welcome-card connect-card"><div className="eyebrow">{synthetic ? 'EXPLORE THE PROTOTYPE' : 'CONNECT & INSPECT'}</div><h2>{synthetic ? 'Meet two fictional profiles' : 'Bring your wearable history'}</h2><p>{synthetic ? 'The same recorded decrease can mean different things. Try a profile and supply its context during review.' : 'Connect read-only Google Health access to inspect available daily steps and sleep sessions. Your records stay in this local workspace.'}</p><label className="checkbox-row"><input type="checkbox" checked={adult} onChange={event => setAdult(event.target.checked)}/>I confirm that I am 18 or older.</label>{synthetic ? <div className="profile-choices"><button className="button primary" disabled={!adult || !!busy} onClick={() => openDemo('usual')}>Profile A · usual device wear<Icon name="arrow"/></button><button className="button secondary" disabled={!adult || !!busy} onClick={() => openDemo('less')}>Profile B · less device wear<Icon name="arrow"/></button></div> : <a className={`button primary ${!adult ? 'disabled' : ''}`} href={adult ? '/api/v1/auth/start?adult_confirmed=true' : undefined} aria-disabled={!adult} onClick={event => { if (!adult) event.preventDefault() }}>Connect Google Health<Icon name="arrow"/></a>}{!synthetic && !session.capabilities?.google_configured && <p className="configuration-note">Google access is not configured yet. Add the OAuth client credentials and encryption key locally before connecting. Your application must also have Google Health API access.</p>}<div className="mini-note"><Icon name="shield" size={16}/>{synthetic ? 'No Google connection is needed. Activity decisions require an enabled model and your consent.' : localModel ? 'Local model processing is off until you opt in.' : 'Model processing is off until you opt in.'}</div></div>
          </section>
        </> : <>
          {screen === 'overview' && <>
            <div className="page-heading heading-row"><div><div className="eyebrow">YOUR ACTIVITY, WITH THE WHOLE PICTURE</div><h1>A moment to check in.</h1><p>Start with what’s recorded. Then add a little context.</p></div><span className="date-badge"><Icon name="calendar" size={17}/>{new Date().toLocaleDateString(undefined, { month: 'long', day: 'numeric' })}</span></div>
            <section className="connection-strip" aria-label="Connection status"><div className="connection-icon"><Icon name="activity"/></div><div><strong>{synthetic ? 'Fictional wearable history' : 'Google Health'}</strong><span>{pretty(connection?.status ?? 'disconnected')} · {synthetic ? 'Synthetic source' : 'Read-only connection'}</span></div>{!synthetic && connection?.status !== "connected" && <a className="button secondary compact" href="/api/v1/auth/start">Connect / reconnect</a>}<button className="button secondary compact" disabled={!!busy} onClick={() => perform('Refreshing your records', async () => { await api('/sync', 'POST', { full: false }); await restore(await api<Session>('/session')) })}><Icon name="refresh" size={16}/>Refresh records</button></section>
            <div className="metrics-grid"><Metric icon="activity" label="LATEST RECORDED STEPS" value={latest?.value?.toLocaleString() ?? '—'} unit="steps" note={latest ? `${dateLabel(latest.date)} · Recorded, not inferred` : 'No observed step values yet'} freshness={connection?.streams?.steps?.last_success}/><Metric icon="moon" label="LATEST MAIN SLEEP" value={(() => { const sleep = [...records].reverse().find(record => record.sleep_minutes != null); return sleep ? `${Math.floor(sleep.sleep_minutes! / 60)}h ${Math.round(sleep.sleep_minutes! % 60)}m` : '—' })()} unit="recorded asleep" note="Displayed for connection verification" freshness={connection?.streams?.sleep?.last_success}/><Metric icon="calendar" label="OBSERVED STEP HISTORY" value={String(observed.length)} unit="days" note="Missing days stay missing" freshness={null}/></div>
            <section className="review-hero"><div className="review-illustration" aria-hidden="true"><div className="orbit orbit-one"/><div className="orbit orbit-two"/><span><Icon name="leaf" size={42}/></span><i className="orbit-dot dot-one"/><i className="orbit-dot dot-two"/></div><div><span className="eyebrow">NUMBERS ARE A STARTING POINT</span><h2>What’s behind your activity?</h2><p>Compare the last 7 completed days with the 14 before them.<br/>{" "}We’ll ask only what’s useful, up to two questions.</p><button className="button primary" disabled={!!busy || !observed.length} onClick={review}>Review my activity<Icon name="arrow" size={18}/></button></div></section>
            <section className="panel records-panel"><div className="section-heading"><div><h2>Your recorded history</h2><p>Daily values, including gaps. Today’s partial data is excluded from comparisons.</p></div><button className="text-button" onClick={() => setShowRecords(!showRecords)}>{showRecords ? 'Show recent days' : 'See all days'}<Icon name="arrow" size={16}/></button></div><RecordsTable records={showRecords ? stepRecords : stepRecords.slice(-7)}/></section>
            <div className="context-note"><Icon name="shield"/><p>A lower step count can reflect less device wear, a busy week, or missing records. It doesn’t establish a change in your actual activity.</p></div>
          </>}
          {screen === 'review' && <>
            <div className="page-heading"><div className="eyebrow">UNDERSTAND & CLARIFY</div><h1>A little context matters.</h1><p>Look at the observation, then tell us what the numbers miss.</p></div>
            {!assessment ? <section className="panel empty-state"><span className="section-icon"><Icon name="activity" size={28}/></span><h2>Begin with your recorded activity</h2><p>We’ll check whether enough fresh history is available for a comparison.</p><button className="button primary" disabled={!!busy} onClick={review}>Review my activity<Icon name="arrow"/></button></section> : <>
              <section className="panel comparison-panel"><div className="section-heading"><div><span className="eyebrow">RECORDED STEPS · PROTOTYPE COMPARISON</span><h2>{assessment.decision.status === 'question' ? 'Let’s understand this together.' : 'Here’s what your context supports.'}</h2></div><span className="status-tag">{pretty(String(comparison?.status ?? 'Observation'))}</span></div><div className="comparison-values"><div><span>Earlier 14 days</span><strong>{number(reference)}<small> median steps</small></strong><span>{String((comparison?.reference as Record<string, unknown> | undefined)?.start ?? '')} – {String((comparison?.reference as Record<string, unknown> | undefined)?.end ?? '')}</span><span>{String(comparison?.reference_count ?? (comparison?.reference as Record<string, unknown> | undefined)?.count ?? '—')} observed days</span></div><span className="comparison-arrow">→</span><div><span>Recent 7 days</span><strong>{number(recent)}<small> median steps</small></strong><span>{String((comparison?.recent as Record<string, unknown> | undefined)?.start ?? '')} – {String((comparison?.recent as Record<string, unknown> | undefined)?.end ?? '')}</span><span>{String(comparison?.recent_count ?? (comparison?.recent as Record<string, unknown> | undefined)?.count ?? '—')} observed days</span></div></div><p className="observation-text">{assessment.explanation}</p>{Array.isArray(comparison?.limitations) && <ul className="comparison-limitations">{comparison.limitations.map((value, index) => <li key={index}>{String(value)}</li>)}</ul>}<button className="text-button" disabled={!!busy} onClick={loadEvidence}>Open evidence<Icon name="arrow" size={16}/></button></section>
              {assessment.what_changed && <div className="changed-note"><Icon name="check"/><div><strong>What your answer changed</strong><p>{assessment.what_changed}</p></div></div>}
              {!modelUnavailable && assessment.question && <section className="panel question-panel"><div className="eyebrow">YOUR CONTEXT · ONE QUESTION AT A TIME</div><h2>{assessment.question.text}</h2><p>Your answer helps decide whether a small activity plan is supported. You can skip.</p><div className="answer-options">{(assessment.question.options ?? assessment.question.answers ?? []).map(option => { const value = typeof option === 'string' ? option : option.value; const label = typeof option === 'string' ? pretty(option) : option.label; return <button className="answer-option" key={value} disabled={!!busy} onClick={() => perform('Adding your context', async () => remember(await api<Assessment>(`/assessments/${assessment.id}/answers`, 'POST', { question_id: assessment.question!.id, answer: value, expected_revision: assessment.revision })))}>{label}<Icon name="arrow" size={17}/></button> })}</div></section>}
              {!modelUnavailable && assessment.decision.status === 'offer_plan' && <section className="panel"><div className="eyebrow">ONE MANAGEABLE NEXT STEP</div><h2>Make a little room for movement.</h2><p>Try one manageable movement habit for the next three days, then review whether it was practical.</p>{assessment.candidates.map(candidate => <div className="candidate" key={candidate.id}><div><strong>{candidate.duration_minutes}-minute easy walk</strong><p>An activity you already feel comfortable doing.</p><ul className="candidate-slots">{candidate.items.map((item, index) => <li key={item.id ?? index}>{dateLabel(item.date)} <span>{itemTime(item)}</span></li>)}</ul></div><button className="button primary" disabled={!!busy} onClick={() => perform('Creating your draft', async () => { setPlan(await api<Plan>(`/assessments/${assessment.id}/draft`, 'POST', { candidate_id: candidate.id, expected_revision: assessment.revision })); setScreen('plan') })}>Choose this habit<Icon name="arrow"/></button></div>)}<p className="guidance-source">General principle: choose manageable activity matched to your ability and preferences. <a href="https://www.cdc.gov/physical-activity-basics/adding-adults/index.html" target="_blank" rel="noreferrer">CDC adult activity guidance ↗</a></p><p className="muted small">The duration and three-day period are prototype choices. No plan starts until you explicitly approve it.{synthetic ? ' This demo exercises synthetic plan mechanics; it does not imply human review of live guidance.' : ''}</p></section>}
              {(modelUnavailable || (!assessment.question && assessment.decision.status !== 'offer_plan')) && <section className="panel outcome-panel"><span className="section-icon"><Icon name="shield"/></span><h2>{modelUnavailable ? modelConsentRequired ? 'Choose whether to enable model review.' : modelSetupRequired ? 'Activity review needs a model.' : 'Model review is unavailable.' : assessment.decision.status === 'defer' ? 'Let’s hold off on a new plan.' : 'Keep the observation in perspective.'}</h2><p>{assessment.explanation}</p><span className="reason-label">{pretty(assessment.decision.reason_code)}</span><div className="button-row"><button className="button secondary" onClick={() => setScreen('settings')}>{modelConsentRequired ? 'Review model consent' : modelSetupRequired ? 'Review model setup' : 'Review my settings'}</button><button className="text-button" disabled={!!busy} onClick={review}>{modelUnavailable ? 'Try review again' : 'Start a new review'}</button></div></section>}
              <div className="processing-note"><Icon name="shield" size={16}/><span>Processing: {processingLabel}. {modelUnavailable ? 'No automatic replacement question or plan was selected. You can still inspect the evidence.' : 'The model selects questions and supported outcomes; the server checks evidence, eligibility, and your explicit approval.'} {modelLocation && `Configured model: ${session?.capabilities?.model_name || 'not selected'} · ${modelLocation}. `}{modelFallbackMessage}{assessment.decision_reused && ' A saved decision was reused for unchanged inputs; no new model request was needed.'}</span></div>
            </>}
          </>}
          {screen === 'plan' && <>
            <div className="page-heading"><div className="eyebrow">CHOOSE · APPROVE · CHECK IN</div><h1>A small plan, on your terms.</h1><p>One manageable habit. Three days. Your choice at every step.</p></div>
            {!plan ? <section className="panel empty-state"><span className="section-icon"><Icon name="calendar" size={28}/></span><h2>No plan selected yet</h2><p>Start with an activity review. If your history and context support a habit, you can choose one here.</p><button className="button primary" onClick={() => setScreen('review')}>Go to activity review<Icon name="arrow"/></button>{synthetic && <button className="text-button demo-past-button" disabled={!!busy} onClick={() => perform('Opening fictional past plan', async () => setPlan(await api<Plan>('/demo/past-plan', 'POST', {})))}>Try a fictional past-plan check-in</button>}</section> : <section className="panel plan-panel"><div className="section-heading"><div><div className="eyebrow">YOUR THREE-DAY HABIT</div><h2>{plan.duration_minutes ?? (plan.action_id?.includes('10') ? 10 : 5)}-minute easy walk</h2><p>Stay with an easy activity you already feel comfortable doing.</p></div><span className={`status-tag ${plan.state === 'active' ? 'green' : ''}`}>{pretty(plan.state)}</span></div>{plan.synthetic || plan.simulated ? <p className="synthetic-note">Fictional past plan · Synthetic check-in demonstration. This does not record real activity.</p> : null}<div className="plan-items">{plan.items.map((item, index) => <PlanItemCard key={item.id} item={item} index={index} plan={plan} disabled={!!busy} onSave={checkin => perform('Saving your check-in', async () => setPlan(await api<Plan>(`/plans/${plan.id}/items/${item.id}/checkin`, 'PUT', checkin)))}/>)}</div>{plan.state === 'draft' && <div className="approval-panel"><Icon name="shield"/><div><strong>This is a draft. It hasn’t started.</strong><p>Check the times above. Approval checks your latest context and records again.</p><button className="button primary" disabled={!!busy} onClick={() => perform('Checking and approving your plan', async () => setPlan(await api<Plan>(`/plans/${plan.id}/approve`, 'POST', { expected_revision: plan.revision })))}>Approve this three-day plan<Icon name="check"/></button></div></div>}{['draft', 'active'].includes(plan.state) && <button className="text-button danger" disabled={!!busy} onClick={() => perform('Cancelling your plan', async () => setPlan(await api<Plan>(`/plans/${plan.id}/cancel`, 'POST', { expected_revision: plan.revision })))}>Cancel this plan</button>}<p className="muted small">Completion and practicality are separate. Missing feedback stays unknown; step counts never mark a walk complete.</p></section>}
          </>}
          {screen === 'settings' && <>
            <div className="page-heading"><div className="eyebrow">YOUR PREFERENCES & PRIVACY</div><h1>Make room for real life.</h1><p>Your availability and comfort determine what can be offered.</p></div>
            <form className="panel settings-form" onSubmit={saveSettings}><h2>Shared activity settings</h2><label className="checkbox-row"><input type="checkbox" checked={settings.adult_confirmed} onChange={event => setSettings({ ...settings, adult_confirmed: event.target.checked })}/>I confirm that I am 18 or older.</label><label className="field">Any current general safety concern or activity restriction?<select value={settings.safety} onChange={event => setSettings({ ...settings, safety: event.target.value as Settings['safety'] })}><option value="unsure">I’m unsure</option><option value="none">No current concern or restriction</option><option value="present">Yes, a concern or restriction is present</option></select></label><p className="field-help">A concern or uncertainty pauses new movement recommendations. This setting is not medical triage.</p><label className="checkbox-row"><input type="checkbox" checked={settings.willing} onChange={event => setSettings({ ...settings, willing: event.target.checked })}/>I am willing and able to take a short easy walk that I already feel comfortable doing.</label><div className="form-columns"><label className="field">Preferred duration<select value={settings.duration_minutes} onChange={event => setSettings({ ...settings, duration_minutes: Number(event.target.value) })}><option value={5}>5 minutes</option><option value={10}>10 minutes</option></select></label><label className="field">Timezone<input required value={settings.timezone} onChange={event => setSettings({ ...settings, timezone: event.target.value })}/></label></div><fieldset className="availability"><legend>Your next three days</legend><p>Choose a possible interval for each day. Leave a day blank if no time is available. A plan needs all three.</p>{settings.availability.map((slot, index) => <div className="availability-row" key={index}><label className="field">Day {index + 1}<input type="date" required value={slot.date} onChange={event => setSettings({ ...settings, availability: settings.availability.map((value, i) => i === index ? { ...value, date: event.target.value } : value) })}/></label><label className="field">From<input type="time" value={slot.start} onChange={event => setSettings({ ...settings, availability: settings.availability.map((value, i) => i === index ? { ...value, start: event.target.value } : value) })}/></label><label className="field">Until<input type="time" value={slot.end} onChange={event => setSettings({ ...settings, availability: settings.availability.map((value, i) => i === index ? { ...value, end: event.target.value } : value) })}/></label></div>)}<p className="field-help">For “evenings impractical,” this prototype treats 18:00 or later as evening. Change your available intervals to correct the assumption.</p></fieldset><hr/><ModelSettings capabilities={session.capabilities} consent={settings.model_consent} onChange={value => setSettings({ ...settings, model_consent: value })}/><button className="button primary" disabled={!!busy} type="submit">Save my settings<Icon name="check"/></button></form>
            <section className="panel privacy-controls"><h2>Connection & local data</h2><p>Disconnect removes saved credentials and stops refreshes. Deletion removes your local application records. Neither is a claim of forensic secure erasure.</p><div className="button-row"><button className="button secondary" disabled={!!busy} onClick={() => perform('Disconnecting', async () => { await api('/connection', 'DELETE'); await restore(await api<Session>('/session')); setNotice('Disconnected. You can also remove access in your Google account permissions.') })}>Disconnect provider</button><button className="text-button" disabled={!!busy} onClick={() => perform('Signing out', async () => { await api('/logout', 'POST', {}); await restore(await api<Session>('/session')) })}>Sign out</button></div><label className="field delete-field">Type DELETE to confirm local-data deletion<input value={deleteConfirmation} onChange={event => setDeleteConfirmation(event.target.value)} autoComplete="off" placeholder="DELETE"/></label><button className="button danger-button" disabled={deleteConfirmation !== 'DELETE' || !!busy} onClick={() => perform('Deleting local data', async () => { await api('/data', 'DELETE', { confirmation: 'DELETE' }); setDeleteConfirmation(''); await restore(await api<Session>('/session')) })}>Delete my local data</button></section>
          </>}
        </>}
        <footer className="page-footer"><span>WellAhead · A little context, a thoughtful next step.</span><span>Local feasibility prototype</span></footer>
      </main>
    </div>
    {evidence !== null && <div className="modal-backdrop" onClick={() => setEvidence(null)}><section className="evidence-dialog" role="dialog" aria-modal="true" aria-labelledby="evidence-title" tabIndex={-1} ref={element => element?.focus()} onClick={event => event.stopPropagation()} onKeyDown={event => { if (event.key === 'Escape') setEvidence(null); if (event.key === 'Tab') { const elements = event.currentTarget.querySelectorAll<HTMLElement>('button, a[href], input, select, [tabindex="0"]'); const first = elements[0]; const last = elements[elements.length - 1]; if (event.shiftKey && (document.activeElement === first || document.activeElement === event.currentTarget)) { event.preventDefault(); last?.focus() } else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() } } }}><div className="section-heading"><div><span className="eyebrow">FROZEN AT REVIEW TIME</span><h2 id="evidence-title">The evidence behind this review</h2></div><button className="icon-button" aria-label="Close evidence" onClick={() => setEvidence(null)}>×</button></div><p>Values, dates, sample counts, and limitations are preserved with this assessment. Later refreshes do not rewrite its explanation.</p><EvidenceView snapshot={evidence} synthetic={synthetic}/></section></div>}
  </div>
}

function Metric({ icon, label, value, unit, note, freshness }: { icon: string; label: string; value: string; unit: string; note: string; freshness?: string | null }) {
  return <section className="metric-card"><div className="metric-label"><span>{label}</span><Icon name={icon} size={19}/></div><div className="metric-value">{value}<span>{unit}</span></div><p>{note}</p>{freshness !== undefined && freshness !== null && <div className="freshness"><span className="local-dot"/>{relativeTime(freshness)}</div>}</section>
}
function RecordsTable({ records }: { records: DailyRecord[] }) {
  return <div className="table-scroll"><table><caption className="sr-only">Daily recorded steps and main-sleep duration</caption><thead><tr><th scope="col">Date</th><th scope="col">Recorded steps</th><th scope="col">Main sleep</th><th scope="col">Record status</th><th scope="col">Device wear</th></tr></thead><tbody>{records.length ? [...records].reverse().map((record, index) => <tr key={`${record.date}-${index}`}><th scope="row">{dateLabel(record.date)}</th><td>{record.value === null ? <span className="missing">Missing</span> : record.value.toLocaleString()}</td><td>{record.sleep_minutes == null ? <span className="missing">{record.sleep_status === "processing" ? "Processing" : "Missing"}</span> : `${Math.floor(record.sleep_minutes / 60)}h ${Math.round(record.sleep_minutes % 60)}m`}</td><td><span className={`record-status ${record.status === 'observed' ? 'observed' : ''}`}><span/>{record.provisional ? 'Provisional' : pretty(record.status)}</span></td><td className="muted">{pretty(record.wear_coverage ?? 'unknown')}</td></tr>) : <tr><td colSpan={5} className="table-empty">No records available. Connect or refresh to inspect your history.</td></tr>}</tbody></table></div>
}
function PlanItemCard({ item, index, plan, disabled, onSave }: { item: PlanItem; index: number; plan: Plan; disabled: boolean; onSave: (value: { completion: string; feasibility: number | null; barrier?: string }) => void }) {
  const saved = item.checkin ?? plan.checkins?.[item.id] ?? item
  const [completion, setCompletion] = useState(saved.completion ?? 'unknown')
  const [feasibility, setFeasibility] = useState<number | null>(saved.feasibility ?? null)
  const [barrier, setBarrier] = useState(saved.barrier ?? '')
  const start = item.start_utc ?? item.starts_at ?? (item.start_local?.includes('T') ? item.start_local : `${item.date}T${item.start ?? item.start_local ?? '23:59'}`)
  const available = ['active', 'completed'].includes(plan.state) && new Date(start).getTime() <= Date.now()
  return <article className="plan-item"><div className="plan-day"><span>{String(index + 1).padStart(2, '0')}</span><div><strong>{dateLabel(item.date)}</strong><p>{itemTime(item)}</p></div><span className="item-completion">{pretty(saved.completion ?? 'unknown')}</span></div>{available ? <form className="checkin-form" onSubmit={event => { event.preventDefault(); onSave({ completion, feasibility, ...(barrier ? { barrier } : {}) }) }}><div className="form-columns"><label className="field">How did it go?<select value={completion} onChange={event => setCompletion(event.target.value)}><option value="unknown">Not recorded</option><option value="done">Done</option><option value="partial">Partly done</option><option value="skipped">Skipped</option></select></label><label className="field">How practical was it?<select value={feasibility ?? ""} onChange={event => setFeasibility(event.target.value ? Number(event.target.value) : null)}><option value="">No response</option><option value={1}>1 · Not practical</option><option value={2}>2 · Difficult</option><option value={3}>3 · Manageable</option><option value={4}>4 · Practical</option><option value={5}>5 · Very practical</option></select></label></div><label className="field">Any barrier? (optional)<select value={barrier} onChange={event => setBarrier(event.target.value)}><option value="">No response</option><option value="busy">Busy</option><option value="timing">Timing did not fit</option><option value="uncomfortable">Activity felt uncomfortable</option><option value="unsure">Unsure</option><option value="other">Other</option></select></label><button className="button secondary compact" disabled={disabled} type="submit">Save check-in</button>{saved.completion && saved.completion !== 'unknown' && <span className="saved-label"><Icon name="check" size={15}/>Saved · Practicality {saved.feasibility == null ? "not recorded" : `${saved.feasibility}/5`}</span>}</form> : <p className="field-help">{plan.state === 'draft' ? 'Approve your plan to activate it.' : plan.state === 'cancelled' ? 'This plan is cancelled.' : 'Check-in opens at the scheduled time.'}</p>}</article>
}
