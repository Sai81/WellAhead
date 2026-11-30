import type { Availability, Settings } from './types'

type Window = { start: string; end: string; count: number; median: number | null }
type RecordValue = { date: string; value: number | null; status: string }
type Guidance = { source_title: string; source_url: string; supported_principle: string; prototype_parameters?: string; review_status: string }
export type EvidenceSnapshot = {
  comparison: {
    reference?: Window; recent?: Window; limitations?: string[]; records?: RecordValue[]
    excluded?: { date: string; reason: string }[]; last_success?: string | null
  }
  context?: Partial<Settings> & { wear_context?: string; practical_barrier?: string; model_backend?: string; model_location?: string; model_name?: string; test_model?: boolean }
  answers?: Record<string, string>
  guidance?: Guidance[]
  notice?: string
}

const answerLabels: Record<string, string> = {
  usual_wear: 'Usual device wear', less_wear: 'Less device wear', unsure: 'Unsure',
  skip: 'Skipped; no confirmation inferred', busy_week: 'A busy week',
  evenings_impractical: 'Evenings are impractical', no_known_barrier: 'No known practical barrier',
}
const reasonLabels: Record<string, string> = {
  missing: 'Missing', missing_or_invalid_value: 'Missing or invalid', invalid: 'Invalid value',
  processing: 'Still processing', provisional: 'Partial; excluded', incomplete_wear: 'Incomplete device wear; excluded',
  duplicate_date: 'Conflicting records; excluded',
}
function count(value: number | null | undefined) {
  return value == null ? 'Not available' : value.toLocaleString(undefined, { maximumFractionDigits: 1 })
}
function label(value: string | undefined) { return value ? answerLabels[value] ?? value.replaceAll('_', ' ') : 'Not yet reported' }

function dailyValues(snapshot: EvidenceSnapshot) {
  const comparison = snapshot.comparison
  const byDate = new Map((comparison.records ?? []).map(row => [row.date, row]))
  const excluded = new Map((comparison.excluded ?? []).map(row => [row.date, row.reason]))
  const start = comparison.reference?.start
  const end = comparison.recent?.end
  if (!start || !end) return []
  const cursor = new Date(`${start}T12:00:00Z`)
  const rows: { date: string; period: string; value: number | null; status: string }[] = []
  // A comparison is bounded to 21 days. UTC iteration preserves its civil-date labels.
  for (let index = 0; index < 21 && cursor.toISOString().slice(0, 10) <= end; index++) {
    const date = cursor.toISOString().slice(0, 10)
    const row = byDate.get(date)
    const exclusion = excluded.get(date)
    rows.push({ date, period: date <= (comparison.reference?.end ?? '') ? 'Earlier period' : 'Recent period',
      value: row?.value ?? null, status: exclusion ? reasonLabels[exclusion] ?? 'Excluded' : row ? 'Included' : 'Missing' })
    cursor.setUTCDate(cursor.getUTCDate() + 1)
  }
  return rows
}

export default function EvidenceView({ snapshot, synthetic }: { snapshot: EvidenceSnapshot; synthetic: boolean }) {
  const { comparison, answers = {}, context = {} } = snapshot
  const windows = [['Earlier 14 days', comparison.reference], ['Recent 7 days', comparison.recent]] as const
  const wear = answers.wear_context ?? context.wear_context
  const barrier = answers.practical_barrier ?? context.practical_barrier
  const testModel = context.test_model === true || context.model_backend === 'fake_model'
  const modelConsentLabel = testModel ? 'Scripted test model consent' : context.model_backend === 'ollama' || context.model_location === 'local' ? 'Local model processing consent' : context.model_backend === 'openai' || context.model_backend === 'gemini' || context.model_location === 'external' ? 'External model processing consent' : 'Model processing consent'
  const contextRows = [
    ['Device wear', label(wear)],
    ['Practical context', label(barrier)],
    ['Safety concern or restriction', context.safety === 'none' ? 'None reported' : context.safety === 'present' ? 'A concern or restriction is present' : 'Unsure or not reported'],
    ['Comfort and willingness', context.willing === true ? 'Willing and able to take a short easy walk' : 'Not confirmed'],
    ['Preferred duration', context.duration_minutes ? `${context.duration_minutes} minutes` : 'Not selected'],
    ['Adult participation', context.adult_confirmed === true ? 'Confirmed' : 'Not confirmed'],
    ['Timezone', context.timezone ?? 'Not selected'],
    [modelConsentLabel, context.model_consent === true ? 'Opted in' : 'Off'],
  ]
  return <div className="readable-evidence">
    <section aria-labelledby="evidence-comparison-heading">
      <h3 id="evidence-comparison-heading">Recorded-step comparison</h3>
      <div className="evidence-window-grid">{windows.map(([title, window]) => <div className="evidence-window" key={title}>
        <h4>{title}</h4>{window ? <><p><time dateTime={window.start}>{window.start}</time> to <time dateTime={window.end}>{window.end}</time></p><strong>{count(window.median)}<span> median recorded steps</span></strong><p>{window.count} valid observed dates</p></> : <p>No comparison window is available.</p>}
      </div>)}</div>
      <p>Today’s partial data is excluded. This prototype needs at least 10 valid earlier dates and 5 recent dates. A decrease requires a recent median at least 25% lower, with at least three recent dates below 75% of the earlier median. These are prototype rules, not clinical criteria.</p>
      {comparison.last_success && <p>Steps last retrieved: <time dateTime={comparison.last_success}>{new Date(comparison.last_success).toLocaleString()}</time>.</p>}
      <h4>What these records cannot tell us</h4>
      {comparison.limitations?.length ? <ul>{comparison.limitations.map((limitation, index) => <li key={index}>{limitation}</li>)}</ul> : <p>No additional data limitation was recorded. The comparison does not establish a cause or a clinical effect.</p>}
    </section>
    <section aria-labelledby="evidence-context-heading">
      <h3 id="evidence-context-heading">What you reported</h3>
      <p>Your answers add context; they are separate from wearable measurements.</p>
      <dl className="evidence-context">{contextRows.map(([title, value]) => <div key={title}><dt>{title}</dt><dd>{value}</dd></div>)}</dl>
      {testModel && <p>Scripted test model (no network calls). This review is automated-test evidence, not a real LLM result.</p>}
      {(context.model_backend === 'ollama' || context.model_location === 'local') && <p>Model location at review time: local Ollama on this computer{context.model_name ? ` (${context.model_name})` : ''}. With consent, only minimized summaries are sent to this local model.</p>}
      {(context.model_backend === 'openai' || context.model_backend === 'gemini' || context.model_location === 'external') && <p>Model location at review time: {context.model_backend === 'gemini' ? 'Google Gemini' : context.model_backend === 'openai' ? 'OpenAI' : 'external provider'}{context.model_name ? ` (${context.model_name})` : ''}. Sending minimized summaries requires external-processing consent.</p>}
      {context.availability?.length ? <><h4>Available intervals you supplied</h4><ul>{context.availability.map((slot: Availability) => <li key={slot.date}><time dateTime={slot.date}>{slot.date}</time> · {slot.start}–{slot.end} ({context.timezone})</li>)}</ul></> : <p>No available intervals were supplied.</p>}
    </section>
    <section aria-labelledby="evidence-values-heading">
      <h3 id="evidence-values-heading">Daily recorded values</h3>
      <p>Only included values contribute to the medians. Missing values are never treated as zero.</p>
      <div className="evidence-table-scroll"><table><caption className="sr-only">Dated step values and whether they were included in the comparison</caption><thead><tr><th scope="col">Civil date</th><th scope="col">Period</th><th scope="col">Recorded steps</th><th scope="col">Use in comparison</th></tr></thead><tbody>{dailyValues(snapshot).map(row => <tr key={row.date}><th scope="row"><time dateTime={row.date}>{row.date}</time></th><td>{row.period}</td><td>{row.value == null ? 'Not available' : count(row.value)}</td><td>{row.status}</td></tr>)}</tbody></table></div>
    </section>
    <section aria-labelledby="evidence-guidance-heading">
      <h3 id="evidence-guidance-heading">Source and review status</h3>
      {(snapshot.guidance ?? []).map((guidance, index) => <div key={index} className="evidence-guidance"><p>{guidance.supported_principle}</p><a href={guidance.source_url} target="_blank" rel="noreferrer">{guidance.source_title} ↗</a>{guidance.prototype_parameters && <p>{guidance.prototype_parameters}</p>}<p><strong>{guidance.review_status === 'approved' ? 'Team review recorded.' : 'Team review is pending. Live recommendations remain disabled.'}</strong></p></div>)}
      {synthetic && <p className="synthetic-note">Synthetic demo plan mechanics only. This does not record or imply human review of live guidance.</p>}
    </section>
  </div>
}
