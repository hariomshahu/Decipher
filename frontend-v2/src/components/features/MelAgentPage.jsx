import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  deleteMelPlan,
  formatMelPlan,
  getMelPlan,
  listMelPlans,
  streamGenerateMelPlan,
  streamMelFollowup,
  streamRegenerateSection,
} from '../../services/api'
import { useAuth } from '../../context/AuthContext'

// ---------------------------------------------------------------------------
// Section ordering / display titles (must match backend SECTION_ORDER)
// ---------------------------------------------------------------------------

const SECTION_ORDER = [
  'program_overview',
  'theory_of_change',
  'logical_framework',
  'indicators',
  'data_collection',
  'evaluation_plan',
  'data_management',
  'analysis_and_reporting',
  'learning_and_adaptation',
  'roles_and_responsibilities',
  'budget',
  'risks_and_mitigation',
  'executive_summary',
]

const SECTION_LABELS = {
  executive_summary: 'Executive Summary',
  program_overview: 'Program Overview',
  theory_of_change: 'Theory of Change',
  logical_framework: 'Logical Framework',
  indicators: 'Indicators',
  data_collection: 'Data Collection',
  evaluation_plan: 'Evaluation Plan',
  data_management: 'Data Management',
  analysis_and_reporting: 'Analysis & Reporting',
  learning_and_adaptation: 'Learning & Adaptation',
  roles_and_responsibilities: 'Roles & Responsibilities',
  budget: 'Budget',
  risks_and_mitigation: 'Risks & Mitigation',
}

// Small inline-icon helpers ---------------------------------------------------

function Icon({ d, size = 16, className = '' }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className}>
      <path d={d} />
    </svg>
  )
}

const ICON_PLUS = 'M12 5v14M5 12h14'
const ICON_TRASH = 'M3 6h18M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2m3 0v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6'
const ICON_CHEVRON_DOWN = 'M6 9l6 6 6-6'
const ICON_CHEVRON_RIGHT = 'M9 6l6 6-6 6'
const ICON_DOWNLOAD = 'M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4M7 10l5 5 5-5M12 15V3'
const ICON_REFRESH = 'M23 4v6h-6M1 20v-6h6M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15'
const ICON_SEND = 'M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z'
const ICON_FILE = 'M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8zM14 2v6h6'
const ICON_BOOK = 'M4 19.5A2.5 2.5 0 016.5 17H20M6.5 2H20v20H6.5A2.5 2.5 0 014 19.5v-15A2.5 2.5 0 016.5 2z'
const ICON_GLOBE = 'M12 2a10 10 0 100 20 10 10 0 000-20zM2 12h20M12 2a15.3 15.3 0 010 20M12 2a15.3 15.3 0 000 20'

// ---------------------------------------------------------------------------
// Top-level page
// ---------------------------------------------------------------------------

export default function MelAgentPage() {
  const { isAuthenticated } = useAuth()
  const [view, setView] = useState('idle') // 'idle' | 'generating' | 'ready'
  const [savedPlans, setSavedPlans] = useState([])
  const [plansLoading, setPlansLoading] = useState(false)
  const [activePlanId, setActivePlanId] = useState(null)
  const [activePlan, setActivePlan] = useState(null) // {programInfo, melPlan, sourceRegistry, chatHistory, ...}
  const [progress, setProgress] = useState([]) // timeline events [{type, message, ts}]
  const [chatPanelOpen, setChatPanelOpen] = useState(true)
  const [sourcesOpen, setSourcesOpen] = useState(false)
  const [highlightedSourceId, setHighlightedSourceId] = useState(null)
  const [error, setError] = useState(null)
  const abortRef = useRef(null)

  // Load saved plans
  const refreshPlans = useCallback(async () => {
    if (!isAuthenticated) {
      setSavedPlans([])
      return
    }
    setPlansLoading(true)
    try {
      const data = await listMelPlans({ limit: 50 })
      if (data?.success) setSavedPlans(data.plans || [])
    } catch (e) {
      console.error('Failed to load MEL plans:', e)
    } finally {
      setPlansLoading(false)
    }
  }, [isAuthenticated])

  useEffect(() => { refreshPlans() }, [refreshPlans])

  // Reset to idle/new
  const handleNewPlan = useCallback(() => {
    if (abortRef.current) abortRef.current.abort()
    abortRef.current = null
    setView('idle')
    setActivePlanId(null)
    setActivePlan(null)
    setProgress([])
    setError(null)
  }, [])

  // Load existing plan
  const handleSelectPlan = useCallback(async (planId) => {
    if (planId === activePlanId) return
    if (abortRef.current) abortRef.current.abort()
    abortRef.current = null
    setError(null)
    setProgress([])
    setView('ready')
    setActivePlanId(planId)
    try {
      const data = await getMelPlan(planId)
      if (data?.success) {
        setActivePlan({
          id: data.plan.id,
          programInfo: data.plan.program_info || {},
          melPlan: data.plan.mel_plan || {},
          sourceRegistry: data.plan.source_registry || [],
          chatHistory: data.plan.chat_history || [],
          version: data.plan.version,
          updatedAt: data.plan.updated_at,
        })
      }
    } catch (e) {
      console.error(e)
      setError('Failed to load plan.')
    }
  }, [activePlanId])

  // Delete a plan
  const handleDeletePlan = useCallback(async (planId, e) => {
    e?.stopPropagation()
    if (!window.confirm('Delete this MEL plan? This cannot be undone.')) return
    setSavedPlans(prev => prev.filter(p => p.id !== planId))
    if (planId === activePlanId) handleNewPlan()
    try { await deleteMelPlan(planId) } catch (err) { console.error(err); refreshPlans() }
  }, [activePlanId, handleNewPlan, refreshPlans])

  // ---------------- generation ----------------
  const handleSubmitForm = useCallback(async (programInfo) => {
    if (abortRef.current) abortRef.current.abort()
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setView('generating')
    setError(null)
    setProgress([{ type: 'status', message: `Starting MEL plan generation for "${programInfo.program_name}"...`, ts: Date.now() }])
    setActivePlan({
      id: null,
      programInfo,
      melPlan: {},
      sourceRegistry: [],
      chatHistory: [],
      version: 0,
    })

    try {
      await streamGenerateMelPlan({
        programInfo,
        onEvent: (evt) => handleStreamEvent(evt, { context: 'generate' }),
        signal: ctrl.signal,
      })
    } catch (e) {
      if (e.name !== 'AbortError') {
        console.error(e)
        setError('Generation failed: ' + (e.message || 'unknown error'))
      }
    }
  }, [])

  // Centralized SSE event handler
  const handleStreamEvent = useCallback((evt, opts = {}) => {
    if (!evt || !evt.type) return
    const ctx = opts.context || 'generate'

    if (evt.type === 'status' || evt.type === 'tool_call' || evt.type === 'tool_result') {
      setProgress(prev => [...prev, { ...evt, ts: Date.now() }])
      return
    }
    if (evt.type === 'section_complete') {
      const { section_name, content } = evt
      setProgress(prev => [...prev, { type: 'section_complete', section_name, ts: Date.now() }])
      setActivePlan(prev => prev ? {
        ...prev,
        melPlan: { ...prev.melPlan, [section_name]: content },
      } : prev)
      return
    }
    if (evt.type === 'sources') {
      const merged = [...(evt.kb || []), ...(evt.web || [])]
      setActivePlan(prev => prev ? { ...prev, sourceRegistry: merged } : prev)
      return
    }
    if (evt.type === 'mel_plan') {
      setActivePlan(prev => prev ? {
        ...prev,
        melPlan: evt.mel_plan || prev.melPlan,
        sourceRegistry: evt.source_registry || prev.sourceRegistry,
      } : prev)
      setView('ready')
      return
    }
    if (evt.type === 'saved') {
      setActivePlanId(evt.plan_id)
      setActivePlan(prev => prev ? { ...prev, id: evt.plan_id, version: evt.version } : prev)
      refreshPlans()
      return
    }
    if (evt.type === 'error') {
      setError(evt.message || 'Stream error')
      setProgress(prev => [...prev, { type: 'error', message: evt.message, ts: Date.now() }])
      return
    }
    if (evt.type === 'done') {
      setView(prev => prev === 'generating' ? 'ready' : prev)
    }
    if (evt.type === 'heartbeat') {
      // ignore
    }
  }, [refreshPlans])

  // Section regenerate
  const handleRegenerateSection = useCallback(async (sectionName, feedback) => {
    if (!activePlan?.id) return
    const ctrl = new AbortController()
    abortRef.current = ctrl
    setProgress(prev => [...prev, { type: 'status', message: `Regenerating ${SECTION_LABELS[sectionName] || sectionName}...`, ts: Date.now() }])
    setError(null)
    try {
      await streamRegenerateSection({
        planId: activePlan.id,
        sectionName,
        feedback,
        onEvent: (evt) => handleStreamEvent(evt, { context: 'regenerate' }),
        signal: ctrl.signal,
      })
    } catch (e) {
      if (e.name !== 'AbortError') {
        console.error(e)
        setError('Regenerate failed: ' + (e.message || 'unknown error'))
      }
    }
  }, [activePlan?.id, handleStreamEvent])

  // Chat followup
  const handleSendChat = useCallback(async (message) => {
    if (!activePlan?.id || !message.trim()) return
    const userMsg = { role: 'user', content: message, timestamp: new Date().toISOString() }
    setActivePlan(prev => prev ? {
      ...prev,
      chatHistory: [...(prev.chatHistory || []), userMsg],
    } : prev)
    setProgress(prev => [...prev, { type: 'status', message: `User: ${message}`, ts: Date.now() }])
    const ctrl = new AbortController()
    abortRef.current = ctrl
    try {
      await streamMelFollowup({
        planId: activePlan.id,
        message,
        onEvent: (evt) => handleStreamEvent(evt, { context: 'chat' }),
        signal: ctrl.signal,
      })
      const assistantMsg = {
        role: 'assistant',
        content: 'Applied your follow-up. Updated sections will appear in the plan.',
        timestamp: new Date().toISOString(),
      }
      setActivePlan(prev => prev ? {
        ...prev,
        chatHistory: [...(prev.chatHistory || []), assistantMsg],
      } : prev)
    } catch (e) {
      if (e.name !== 'AbortError') console.error(e)
    }
  }, [activePlan?.id, handleStreamEvent])

  // Download as text
  const handleDownload = useCallback(async () => {
    if (!activePlan?.melPlan) return
    try {
      const data = await formatMelPlan(activePlan.melPlan)
      if (data?.success) {
        const blob = new Blob([data.formatted_text], { type: 'text/plain' })
        const url = URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        const safeName = (activePlan.programInfo?.program_name || 'mel-plan').replace(/[^A-Za-z0-9_-]+/g, '_')
        a.download = `${safeName}_MEL_Plan.txt`
        document.body.appendChild(a); a.click(); a.remove()
        URL.revokeObjectURL(url)
      }
    } catch (e) {
      console.error(e); setError('Download failed.')
    }
  }, [activePlan])

  const sectionsCompleted = useMemo(() => {
    if (!activePlan?.melPlan) return 0
    return SECTION_ORDER.filter(s => s in activePlan.melPlan).length
  }, [activePlan?.melPlan])

  return (
    <div className="flex h-full overflow-hidden bg-[#F6F5F8]">
      {/* Left rail */}
      <PlansList
        plans={savedPlans}
        loading={plansLoading}
        activeId={activePlanId}
        onSelect={handleSelectPlan}
        onDelete={handleDeletePlan}
        onNewPlan={handleNewPlan}
      />

      {/* Center pane */}
      <div className="flex-1 flex flex-col min-w-0 bg-white">
        <CenterHeader
          view={view}
          activePlan={activePlan}
          sectionsCompleted={sectionsCompleted}
          chatPanelOpen={chatPanelOpen}
          onToggleChat={() => setChatPanelOpen(v => !v)}
          onOpenSources={() => setSourcesOpen(true)}
          onDownload={handleDownload}
        />

        <div className="flex-1 overflow-y-auto scrollbar-thin">
          {error && (
            <div className="mx-6 mt-4 px-4 py-3 bg-red-50 border border-red-100 rounded-lg text-sm text-red-700">
              {error}
            </div>
          )}

          {view === 'idle' && <ProgramInfoForm onSubmit={handleSubmitForm} />}

          {view === 'generating' && (
            <GeneratingPane
              progress={progress}
              activePlan={activePlan}
              onCitationClick={(sid) => { setHighlightedSourceId(sid); setSourcesOpen(true) }}
            />
          )}

          {view === 'ready' && activePlan && (
            <ReadyPlanPane
              plan={activePlan}
              progress={progress}
              onRegenerateSection={handleRegenerateSection}
              onCitationClick={(sid) => { setHighlightedSourceId(sid); setSourcesOpen(true) }}
            />
          )}
        </div>
      </div>

      {/* Right chat panel */}
      {chatPanelOpen && (
        <ChatSidePanel
          plan={activePlan}
          enabled={view === 'ready' && !!activePlan?.id}
          onSend={handleSendChat}
          onClose={() => setChatPanelOpen(false)}
        />
      )}

      {/* Sources drawer */}
      {sourcesOpen && (
        <SourcesDrawer
          sources={activePlan?.sourceRegistry || []}
          highlightId={highlightedSourceId}
          onClose={() => setSourcesOpen(false)}
        />
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Left rail
// ---------------------------------------------------------------------------

function PlansList({ plans, loading, activeId, onSelect, onDelete, onNewPlan }) {
  return (
    <aside className="w-64 shrink-0 border-r border-gray-100 bg-white flex flex-col">
      <div className="p-3 border-b border-gray-100">
        <button
          onClick={onNewPlan}
          className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-brand-green text-white text-sm font-medium hover:opacity-90 transition"
        >
          <Icon d={ICON_PLUS} /> New MEL plan
        </button>
      </div>
      <div className="flex-1 overflow-y-auto scrollbar-thin px-2 py-2">
        <div className="px-2 py-1 text-[11px] font-semibold uppercase tracking-wider text-gray-400">
          Saved plans
        </div>
        {loading && <div className="px-3 py-2 text-xs text-gray-400">Loading...</div>}
        {!loading && plans.length === 0 && (
          <div className="px-3 py-3 text-xs text-gray-400">No plans yet.</div>
        )}
        {plans.map(p => (
          <button
            key={p.id}
            onClick={() => onSelect(p.id)}
            className={`group w-full text-left px-3 py-2 rounded-md mb-0.5 transition ${
              activeId === p.id ? 'bg-brand-green/10 text-brand-green' : 'hover:bg-gray-50 text-gray-700'
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="text-sm font-medium truncate">{p.title || 'Untitled'}</div>
                <div className="text-[11px] text-gray-400 mt-0.5">
                  v{p.version} · {p.updated_at?.slice(0, 10)}
                </div>
              </div>
              <button
                onClick={(e) => onDelete(p.id, e)}
                className="opacity-0 group-hover:opacity-100 text-gray-400 hover:text-red-500 transition shrink-0"
                title="Delete"
              >
                <Icon d={ICON_TRASH} size={14} />
              </button>
            </div>
          </button>
        ))}
      </div>
    </aside>
  )
}

// ---------------------------------------------------------------------------
// Center header
// ---------------------------------------------------------------------------

function CenterHeader({ view, activePlan, sectionsCompleted, chatPanelOpen, onToggleChat, onOpenSources, onDownload }) {
  const rawTitle = activePlan?.programInfo?.program_name || 'New MEL plan'
  const title = typeof rawTitle === 'string'
    ? rawTitle.replace(/&#x27;/g, "'").replace(/^\s*['"]+|['"]+\s*$/g, '')
    : rawTitle
  const totalSections = SECTION_ORDER.length

  return (
    <div className="border-b border-gray-100 px-6 py-3 flex items-center justify-between gap-3 shrink-0">
      <div className="min-w-0">
        <div className="text-sm font-semibold text-gray-900 truncate">{title}</div>
        <div className="text-xs text-gray-500 mt-0.5">
          {view === 'idle' && 'Fill in the program details to start.'}
          {view === 'generating' && `Generating · ${sectionsCompleted}/${totalSections} sections written`}
          {view === 'ready' && (
            <>v{activePlan?.version || 1} · {sectionsCompleted}/{totalSections} sections{activePlan?.updatedAt ? ` · updated ${activePlan.updatedAt.slice(0, 10)}` : ''}</>
          )}
        </div>
      </div>
      <div className="flex items-center gap-2 shrink-0">
        {view === 'ready' && activePlan?.sourceRegistry?.length > 0 && (
          <button onClick={onOpenSources} className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs text-gray-700 border border-gray-200 rounded-lg hover:bg-gray-50">
            <Icon d={ICON_BOOK} size={14} /> Sources ({activePlan.sourceRegistry.length})
          </button>
        )}
        {view === 'ready' && (
          <button onClick={onDownload} className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs text-gray-700 border border-gray-200 rounded-lg hover:bg-gray-50">
            <Icon d={ICON_DOWNLOAD} size={14} /> Download
          </button>
        )}
        <button onClick={onToggleChat} className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs rounded-lg border ${chatPanelOpen ? 'bg-brand-green/10 border-brand-green/30 text-brand-green' : 'border-gray-200 text-gray-700 hover:bg-gray-50'}`}>
          {chatPanelOpen ? 'Hide chat' : 'Show chat'}
        </button>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Idle: program info form
// ---------------------------------------------------------------------------

function ProgramInfoForm({ onSubmit }) {
  const [programName, setProgramName] = useState('')
  const [description, setDescription] = useState('')
  const [duration, setDuration] = useState('')
  const [location, setLocation] = useState('')
  const [beneficiaries, setBeneficiaries] = useState('')
  const [budget, setBudget] = useState('')
  const [objectives, setObjectives] = useState([''])
  const [sectors, setSectors] = useState([''])
  const [organizations, setOrganizations] = useState([''])

  const cleanList = (arr) => arr.map(s => s.trim()).filter(Boolean)

  const submit = (e) => {
    e.preventDefault()
    if (!programName.trim() || !description.trim()) return
    onSubmit({
      program_name: programName.trim(),
      description: description.trim(),
      duration: duration.trim(),
      location: location.trim(),
      target_beneficiaries: beneficiaries.trim(),
      budget: budget.trim(),
      objectives: cleanList(objectives),
      sectors: cleanList(sectors),
      organizations: cleanList(organizations),
    })
  }

  return (
    <div className="max-w-3xl mx-auto px-6 py-6">
      <div className="mb-5">
        <h2 className="text-lg font-semibold text-gray-900">Tell me about your program</h2>
        <p className="text-sm text-gray-500 mt-1">
          The MEL agent will plan, search the USAID knowledge base + open web, extract real indicators from similar programs, and write a complete MEL plan. Required fields are marked with *.
        </p>
      </div>

      <form onSubmit={submit} className="space-y-4">
        <Field label="Program Name" required>
          <input
            value={programName}
            onChange={(e) => setProgramName(e.target.value)}
            placeholder="e.g. Rural Health Improvement Initiative"
            className={inputCls}
            required
          />
        </Field>

        <Field label="Program Description" required>
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            rows={4}
            placeholder="A 3-5 sentence description of what the program does, its target population, and its main strategies."
            className={inputCls}
            required
          />
        </Field>

        <ListField label="Objectives" items={objectives} setItems={setObjectives} placeholder="e.g. Reduce maternal mortality by 30%" />

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <Field label="Duration"><input value={duration} onChange={e => setDuration(e.target.value)} placeholder="e.g. 3 years (2025-2028)" className={inputCls} /></Field>
          <Field label="Location"><input value={location} onChange={e => setLocation(e.target.value)} placeholder="e.g. Kenya, Rural Areas" className={inputCls} /></Field>
        </div>

        <Field label="Target Beneficiaries">
          <input value={beneficiaries} onChange={e => setBeneficiaries(e.target.value)} placeholder="e.g. Pregnant women, children under 5, community health workers" className={inputCls} />
        </Field>

        <Field label="Budget">
          <input value={budget} onChange={e => setBudget(e.target.value)} placeholder="e.g. $2.5 million USD" className={inputCls} />
        </Field>

        <ListField label="Sectors" items={sectors} setItems={setSectors} placeholder="e.g. Health, Capacity Building" />
        <ListField label="Implementing Organizations" items={organizations} setItems={setOrganizations} placeholder="e.g. Ministry of Health Kenya" />

        <div className="pt-2">
          <button
            type="submit"
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-brand-green text-white text-sm font-medium hover:opacity-90 transition disabled:opacity-50"
            disabled={!programName.trim() || !description.trim()}
          >
            Generate MEL plan
          </button>
        </div>
      </form>
    </div>
  )
}

const inputCls = 'w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:border-brand-green/50 focus:ring-1 focus:ring-brand-green/20 placeholder:text-gray-400'

function Field({ label, required, children }) {
  return (
    <div>
      <label className="block text-xs font-semibold text-gray-700 mb-1.5">
        {label}{required && <span className="text-red-500 ml-0.5">*</span>}
      </label>
      {children}
    </div>
  )
}

function ListField({ label, items, setItems, placeholder }) {
  const update = (i, v) => setItems(items.map((x, idx) => idx === i ? v : x))
  const add = () => setItems([...items, ''])
  const remove = (i) => setItems(items.filter((_, idx) => idx !== i))
  return (
    <div>
      <label className="block text-xs font-semibold text-gray-700 mb-1.5">{label}</label>
      <div className="space-y-1.5">
        {items.map((it, i) => (
          <div key={i} className="flex items-center gap-2">
            <input value={it} onChange={(e) => update(i, e.target.value)} placeholder={placeholder} className={inputCls} />
            {items.length > 1 && (
              <button type="button" onClick={() => remove(i)} className="text-gray-400 hover:text-red-500">
                <Icon d={ICON_TRASH} size={14} />
              </button>
            )}
          </div>
        ))}
        <button type="button" onClick={add} className="text-xs text-brand-green hover:underline inline-flex items-center gap-1">
          <Icon d={ICON_PLUS} size={12} /> Add another
        </button>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Generating: timeline + (live) sections preview
// ---------------------------------------------------------------------------

function GeneratingPane({ progress, activePlan, onCitationClick }) {
  return (
    <div className="max-w-4xl mx-auto px-6 py-6 space-y-6">
      <ProgressTimeline progress={progress} />
      {activePlan && Object.keys(activePlan.melPlan || {}).length > 0 && (
        <div className="border-t border-gray-100 pt-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-gray-400 mb-2">
            Sections so far
          </div>
          <div className="space-y-3">
            {SECTION_ORDER.filter(s => s in activePlan.melPlan).map(s => (
              <SectionCard
                key={s}
                sectionName={s}
                content={activePlan.melPlan[s]}
                sourceRegistry={activePlan.sourceRegistry || []}
                onCitationClick={onCitationClick}
                onRegenerate={null}
              />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function ProgressTimeline({ progress }) {
  return (
    <div>
      <div className="text-xs font-semibold uppercase tracking-wider text-gray-400 mb-2">
        Progress
      </div>
      <ol className="space-y-1.5">
        {progress.map((p, i) => {
          let icon = '·'
          let text = p.message || ''
          let cls = 'text-gray-600'
          if (p.type === 'tool_call') { icon = '→'; cls = 'text-blue-600'; text = p.summary || `Calling ${p.tool}` }
          else if (p.type === 'tool_result') { icon = '✓'; cls = 'text-emerald-600'; text = p.summary || `${p.tool} done` }
          else if (p.type === 'section_complete') { icon = '✓'; cls = 'text-brand-green font-medium'; text = `Section complete: ${SECTION_LABELS[p.section_name] || p.section_name}` }
          else if (p.type === 'error') { icon = '!'; cls = 'text-red-600' }
          return (
            <li key={i} className={`text-[13px] flex gap-2 leading-relaxed ${cls}`}>
              <span className="w-4 shrink-0 text-center">{icon}</span>
              <span className="flex-1">{text}</span>
            </li>
          )
        })}
      </ol>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Ready: rendered plan with collapsible sections + per-section regenerate
// ---------------------------------------------------------------------------

function ReadyPlanPane({ plan, progress, onRegenerateSection, onCitationClick }) {
  return (
    <div className="max-w-4xl mx-auto px-6 py-6">
      {progress.length > 0 && (
        <details className="mb-4 group">
          <summary className="cursor-pointer text-xs font-semibold uppercase tracking-wider text-gray-400 hover:text-gray-600">
            Activity ({progress.length})
          </summary>
          <div className="mt-2 max-h-64 overflow-y-auto px-3 py-2 bg-gray-50 rounded-lg border border-gray-100">
            <ProgressTimeline progress={progress} />
          </div>
        </details>
      )}

      <div className="space-y-3">
        {SECTION_ORDER.filter(s => s in (plan.melPlan || {})).map(s => (
          <SectionCard
            key={s}
            sectionName={s}
            content={plan.melPlan[s]}
            sourceRegistry={plan.sourceRegistry || []}
            onCitationClick={onCitationClick}
            onRegenerate={onRegenerateSection}
          />
        ))}
      </div>
    </div>
  )
}

function SectionCard({ sectionName, content, sourceRegistry, onCitationClick, onRegenerate }) {
  const [open, setOpen] = useState(true)
  const [showRegenForm, setShowRegenForm] = useState(false)
  const [feedback, setFeedback] = useState('')

  const submitRegenerate = () => {
    if (onRegenerate) onRegenerate(sectionName, feedback.trim() || null)
    setShowRegenForm(false); setFeedback('')
  }

  return (
    <div className="bg-white border border-gray-100 rounded-xl overflow-hidden">
      <button
        onClick={() => setOpen(o => !o)}
        className="w-full flex items-center justify-between px-4 py-3 hover:bg-gray-50 text-left"
      >
        <div className="flex items-center gap-2 min-w-0">
          <Icon d={open ? ICON_CHEVRON_DOWN : ICON_CHEVRON_RIGHT} size={14} className="text-gray-400" />
          <span className="text-sm font-semibold text-gray-900">{SECTION_LABELS[sectionName] || sectionName}</span>
        </div>
        {onRegenerate && (
          <span
            role="button"
            tabIndex={0}
            onClick={(e) => { e.stopPropagation(); setShowRegenForm(s => !s) }}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.stopPropagation(); setShowRegenForm(s => !s) } }}
            className="text-xs text-brand-green hover:underline inline-flex items-center gap-1 cursor-pointer"
          >
            <Icon d={ICON_REFRESH} size={12} /> Regenerate
          </span>
        )}
      </button>

      {showRegenForm && open && (
        <div className="px-4 py-3 border-t border-gray-100 bg-gray-50">
          <textarea
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
            rows={2}
            placeholder="Optional: tell the agent what to change (e.g. 'Add disability disaggregation to all indicators')"
            className={inputCls + ' bg-white'}
          />
          <div className="mt-2 flex items-center gap-2">
            <button
              onClick={submitRegenerate}
              className="px-3 py-1.5 text-xs rounded-md bg-brand-green text-white font-medium hover:opacity-90"
            >
              Regenerate section
            </button>
            <button
              onClick={() => { setShowRegenForm(false); setFeedback('') }}
              className="px-3 py-1.5 text-xs rounded-md border border-gray-200 text-gray-600 hover:bg-white"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {open && (
        <div className="px-4 py-3 border-t border-gray-100">
          <SectionContent
            sectionName={sectionName}
            content={content}
            sourceRegistry={sourceRegistry}
            onCitationClick={onCitationClick}
          />
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Section content renderer (per-section structure-aware)
// ---------------------------------------------------------------------------

function SectionContent({ sectionName, content, sourceRegistry, onCitationClick }) {
  if (content === null || content === undefined) {
    return <p className="text-sm text-gray-400 italic">No content yet.</p>
  }
  switch (sectionName) {
    case 'executive_summary':
      return <Para text={typeof content === 'string' ? content : JSON.stringify(content)} sources={sourceRegistry} onCitationClick={onCitationClick} />
    case 'program_overview':
      return <ProgramOverviewView c={content} />
    case 'theory_of_change':
      return <TheoryOfChangeView c={content} />
    case 'logical_framework':
      return <LogicalFrameworkView c={content} sources={sourceRegistry} onCitationClick={onCitationClick} />
    case 'indicators':
      return <IndicatorsView indicators={Array.isArray(content) ? content : (content?.indicators || [])} sources={sourceRegistry} onCitationClick={onCitationClick} />
    case 'data_collection':
      return <DataCollectionView c={content} />
    case 'evaluation_plan':
      return <EvaluationPlanView c={content} sources={sourceRegistry} onCitationClick={onCitationClick} />
    case 'data_management':
      return <KeyValueGrid c={content} fields={['system','storage','security','access_control','backup','data_retention']} />
    case 'analysis_and_reporting':
      return <AnalysisReportingView c={content} />
    case 'learning_and_adaptation':
      return <LearningView c={content} />
    case 'roles_and_responsibilities':
      return <RolesView roles={Array.isArray(content) ? content : (content?.roles || [])} />
    case 'budget':
      return <BudgetView c={content} sources={sourceRegistry} onCitationClick={onCitationClick} />
    case 'risks_and_mitigation':
      return <RisksView risks={Array.isArray(content) ? content : (content?.risks || [])} />
    default:
      return <pre className="text-xs bg-gray-50 p-3 rounded overflow-x-auto">{JSON.stringify(content, null, 2)}</pre>
  }
}

// Citation chips in free-text (matches "kb-3" / "web-2" tokens)
function renderWithCitations(text, sources, onCitationClick) {
  if (!text || typeof text !== 'string') return text
  const re = /\b(kb-\d+|web-\d+)\b/g
  const parts = []
  let last = 0
  let m
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index))
    const sid = m[1]
    parts.push(<CitationChip key={`${sid}-${m.index}`} sid={sid} sources={sources} onClick={onCitationClick} />)
    last = re.lastIndex
  }
  if (last < text.length) parts.push(text.slice(last))
  return parts
}

function CitationChip({ sid, sources, onClick }) {
  const found = (sources || []).find(s => s.source_id === sid)
  const cls = found
    ? (sid.startsWith('kb-') ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-sky-50 text-sky-700 border-sky-200')
    : 'bg-gray-100 text-gray-500 border-gray-200'
  return (
    <button
      onClick={() => onClick && onClick(sid)}
      className={`inline-flex items-center px-1.5 py-px text-[11px] font-mono rounded border ${cls} hover:opacity-80 transition mx-0.5`}
      title={found?.title || sid}
    >
      {sid}
    </button>
  )
}

function CitationLine({ value, source, sources, onCitationClick }) {
  return (
    <span>
      {renderWithCitations(value || '', sources, onCitationClick)}
      {source && (
        <> <CitationChip sid={source} sources={sources} onClick={onCitationClick} /></>
      )}
    </span>
  )
}

function Para({ text, sources, onCitationClick }) {
  return <p className="text-[14px] leading-[1.7] text-gray-700 whitespace-pre-wrap">{renderWithCitations(cleanText(text), sources, onCitationClick)}</p>
}

function BulletList({ items }) {
  if (!Array.isArray(items) || items.length === 0) return null
  return (
    <ul className="list-disc list-outside ml-5 space-y-1 text-[14px] text-gray-700">
      {items.map((it, i) => <li key={i}>{typeof it === 'string' ? it : JSON.stringify(it)}</li>)}
    </ul>
  )
}

function KV({ k, v }) {
  return (
    <div className="flex gap-2 text-sm">
      <span className="text-gray-500 shrink-0">{k}:</span>
      <span className="text-gray-800 min-w-0">{v ?? <em className="text-gray-400">N/A</em>}</span>
    </div>
  )
}

// Strip surrounding quotes and any inline `source_id: ...` litter the LLM
// sometimes adds. The backend already does this, but display defensively
// in case an older saved plan was generated before that fix shipped.
function cleanText(s) {
  if (s == null) return s
  if (typeof s !== 'string') return s
  let out = s
    .replace(/&#x27;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
  // Strip wrapping single/double quotes
  out = out.replace(/^\s*['"]+|['"]+\s*$/g, '')
  // Strip trailing inline citation litter (source_id: kb-3, *_source='kb-3', etc.)
  out = out.replace(/[\s,;.()'"]*(?:\*?_?source(?:_id)?\s*[:=]\s*['"]?[\w\-,\s]+['"]?|\(?\s*[Ss]ource\s*[:=]\s*['"]?[\w\-,\s]+['"]?\)?)[\s.;,)]*$/g, '').trimEnd()
  return out
}

function ProgramOverviewView({ c }) {
  return (
    <div className="space-y-2">
      <KV k="Program" v={cleanText(c?.program_name)} />
      <KV k="Description" v={cleanText(c?.description)} />
      <KV k="Duration" v={cleanText(c?.duration)} />
      <KV k="Location" v={cleanText(c?.location)} />
      <KV k="Target Beneficiaries" v={cleanText(c?.target_beneficiaries)} />
      {c?.objectives?.length ? <div><div className="text-xs text-gray-500 mb-1">Objectives</div><BulletList items={c.objectives.map(cleanText)} /></div> : null}
      {c?.key_stakeholders?.length ? <div><div className="text-xs text-gray-500 mb-1">Key Stakeholders</div><BulletList items={c.key_stakeholders.map(cleanText)} /></div> : null}
    </div>
  )
}

function TheoryOfChangeView({ c }) {
  return (
    <div className="space-y-3">
      {c?.description && <p className="text-[14px] text-gray-700 whitespace-pre-wrap">{c.description}</p>}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {['inputs','activities','outputs','impact'].map(k => c?.[k]?.length ? (
          <div key={k}>
            <div className="text-xs font-semibold text-gray-600 capitalize mb-1">{k}</div>
            <BulletList items={c[k]} />
          </div>
        ) : null)}
      </div>
      {c?.outcomes && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {['short_term','medium_term','long_term'].map(k => c.outcomes?.[k]?.length ? (
            <div key={k}>
              <div className="text-xs font-semibold text-gray-600 mb-1">{k.replace('_', ' ')} outcomes</div>
              <BulletList items={c.outcomes[k]} />
            </div>
          ) : null)}
        </div>
      )}
    </div>
  )
}

function IndicatorRow({ ind, sources, onCitationClick }) {
  return (
    <div className="border border-gray-100 rounded-lg p-3 text-sm">
      <div className="flex items-baseline gap-2 mb-1">
        <span className="text-[11px] font-mono text-gray-500">{ind.indicator_id || '—'}</span>
        <span className={`text-[10px] uppercase tracking-wider px-1.5 py-px rounded ${
          ind.type === 'impact' ? 'bg-purple-50 text-purple-600' :
          ind.type === 'outcome' ? 'bg-blue-50 text-blue-600' : 'bg-gray-100 text-gray-600'
        }`}>{ind.type || 'output'}</span>
        <span className="font-medium text-gray-900">{ind.name}</span>
      </div>
      {ind.description && <p className="text-[13px] text-gray-600 mb-1.5">{ind.description}</p>}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-1 text-[13px] text-gray-700">
        <KV k="Baseline" v={<CitationLine value={ind.baseline} source={ind.baseline_source} sources={sources} onCitationClick={onCitationClick} />} />
        <KV k="Unit" v={ind.unit} />
        <KV k="Frequency" v={ind.frequency} />
        <KV k="Data Source" v={ind.data_source} />
        <KV k="Method" v={<CitationLine value={ind.collection_method} source={ind.method_source} sources={sources} onCitationClick={onCitationClick} />} />
        <KV k="Responsible" v={ind.responsible_party || ind.responsibility} />
      </div>
      {ind.targets?.length > 0 && (
        <div className="mt-2">
          <div className="text-[11px] text-gray-500 mb-1">Targets</div>
          <div className="flex flex-wrap gap-1.5">
            {ind.targets.map((t, i) => (
              <span key={i} className="text-[12px] bg-gray-50 border border-gray-100 px-2 py-0.5 rounded">
                <span className="text-gray-500">{t.period}:</span>{' '}
                <CitationLine value={t.target_value} source={t.target_source} sources={sources} onCitationClick={onCitationClick} />
              </span>
            ))}
          </div>
        </div>
      )}
      {ind.disaggregation?.length > 0 && (
        <div className="mt-2 text-[12px] text-gray-500">
          Disaggregation: {ind.disaggregation.join(', ')}
        </div>
      )}
      {ind.indicator_source && (
        <div className="mt-1 text-[11px] text-gray-500 inline-flex items-center gap-1">
          Adapted from <CitationChip sid={ind.indicator_source} sources={sources} onClick={onCitationClick} />
        </div>
      )}
    </div>
  )
}

function IndicatorsView({ indicators, sources, onCitationClick }) {
  if (!indicators?.length) return <p className="text-sm text-gray-400 italic">No indicators yet.</p>
  return (
    <div className="space-y-2">
      {indicators.map((ind, i) => <IndicatorRow key={i} ind={ind} sources={sources} onCitationClick={onCitationClick} />)}
    </div>
  )
}

function LogicalFrameworkView({ c, sources, onCitationClick }) {
  return (
    <div className="space-y-3 text-sm">
      <KV k="Goal" v={c?.goal} />
      {c?.outcomes?.map((oc, i) => (
        <div key={i} className="border border-gray-100 rounded-lg p-3">
          <div className="text-sm font-medium text-gray-900 mb-2">Outcome {i+1}: {oc.outcome}</div>
          {oc.indicators?.length > 0 && (
            <div className="space-y-2 mb-2">
              {oc.indicators.map((ind, j) => (
                <div key={j} className="text-[13px] pl-3 border-l-2 border-gray-100">
                  <div className="font-medium text-gray-800">{ind.name}</div>
                  {ind.description && <div className="text-gray-600">{ind.description}</div>}
                  <div className="text-gray-500 mt-1 grid grid-cols-1 md:grid-cols-2 gap-x-4">
                    <span>Baseline: <CitationLine value={ind.baseline} source={ind.baseline_source} sources={sources} onCitationClick={onCitationClick} /></span>
                    <span>Target: <CitationLine value={ind.target} source={ind.target_source} sources={sources} onCitationClick={onCitationClick} /></span>
                  </div>
                </div>
              ))}
            </div>
          )}
          {oc.assumptions?.length > 0 && (
            <div>
              <div className="text-[11px] text-gray-500 mb-0.5">Assumptions</div>
              <BulletList items={oc.assumptions} />
            </div>
          )}
        </div>
      ))}
    </div>
  )
}

function DataCollectionView({ c }) {
  return (
    <div className="space-y-3 text-sm">
      {c?.methods?.length > 0 && (
        <div className="space-y-2">
          {c.methods.map((m, i) => (
            <div key={i} className="border border-gray-100 rounded-lg p-3">
              <div className="font-medium text-gray-900">{m.method}</div>
              {m.description && <div className="text-gray-600 text-[13px] mb-1">{m.description}</div>}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-1 text-[13px]">
                <KV k="Frequency" v={m.frequency} />
                <KV k="Responsibility" v={m.responsibility} />
              </div>
              {m.tools?.length > 0 && <div className="text-[12px] text-gray-500 mt-1">Tools: {m.tools.join(', ')}</div>}
              {m.indicators_measured?.length > 0 && <div className="text-[12px] text-gray-500">Indicators: {m.indicators_measured.join(', ')}</div>}
            </div>
          ))}
        </div>
      )}
      {c?.data_quality_assurance && (
        <div className="bg-gray-50 rounded-lg p-3">
          <div className="text-xs font-semibold text-gray-700 mb-1">Quality Assurance</div>
          {c.data_quality_assurance.checks?.length > 0 && <BulletList items={c.data_quality_assurance.checks} />}
          <KV k="Validation" v={c.data_quality_assurance.validation_process} />
          <KV k="Storage" v={c.data_quality_assurance.storage} />
        </div>
      )}
      {c?.timeline?.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-gray-700 mb-1">Timeline</div>
          <ul className="text-[13px] text-gray-700 space-y-0.5">
            {c.timeline.map((t, i) => (
              <li key={i}><span className="text-gray-500 mr-2">{t.month}:</span>{t.activity} <span className="text-gray-400">({t.responsibility})</span></li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function EvaluationPlanView({ c, sources, onCitationClick }) {
  const evalBlock = (block, label) => block ? (
    <div className="border border-gray-100 rounded-lg p-3 text-sm">
      <div className="font-medium text-gray-900 mb-1.5">{label}</div>
      <KV k="Purpose" v={block.purpose} />
      <KV k="Methodology" v={<CitationLine value={block.methodology} source={block.methodology_source} sources={sources} onCitationClick={onCitationClick} />} />
      <KV k="Timeline" v={<CitationLine value={block.timeline} source={block.timeline_source} sources={sources} onCitationClick={onCitationClick} />} />
      <KV k="Responsible" v={block.responsible_party} />
    </div>
  ) : null
  return (
    <div className="space-y-3">
      {evalBlock(c?.baseline_study, 'Baseline study')}
      {evalBlock(c?.midterm_evaluation, 'Midterm evaluation')}
      {evalBlock(c?.final_evaluation, 'Final evaluation')}
      {c?.learning_studies?.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-gray-700 mb-1">Learning Studies</div>
          <div className="space-y-1.5">
            {c.learning_studies.map((s, i) => (
              <div key={i} className="text-[13px] border-l-2 border-gray-100 pl-3">
                <div className="font-medium text-gray-800">{s.topic}</div>
                <div className="text-gray-600">{s.purpose}</div>
                <div className="text-gray-500">{s.methodology} · {s.timeline}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

function KeyValueGrid({ c, fields }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-1 text-sm">
      {fields.map(f => <KV key={f} k={f.replace(/_/g, ' ')} v={c?.[f]} />)}
    </div>
  )
}

function AnalysisReportingView({ c }) {
  return (
    <div className="space-y-3 text-sm">
      <KV k="Analysis Frequency" v={c?.analysis_frequency} />
      {c?.reporting_schedule?.length > 0 && (
        <div className="space-y-1.5">
          <div className="text-xs font-semibold text-gray-700">Reporting Schedule</div>
          {c.reporting_schedule.map((r, i) => (
            <div key={i} className="border border-gray-100 rounded-md p-2 text-[13px]">
              <div className="font-medium text-gray-800">{r.report_type}</div>
              <div className="text-gray-500">{r.frequency} · {r.audience} · {r.format}</div>
              <div className="text-gray-500">Responsibility: {r.responsibility}</div>
            </div>
          ))}
        </div>
      )}
      {c?.dashboard_indicators?.length > 0 && (
        <div className="text-[13px] text-gray-700">
          Dashboard indicators: {c.dashboard_indicators.join(', ')}
        </div>
      )}
    </div>
  )
}

function LearningView({ c }) {
  return (
    <div className="space-y-3 text-sm">
      {c?.learning_questions?.length > 0 && <div><div className="text-xs font-semibold text-gray-700 mb-1">Learning questions</div><BulletList items={c.learning_questions} /></div>}
      {c?.adaptation_mechanisms?.length > 0 && <div><div className="text-xs font-semibold text-gray-700 mb-1">Adaptation mechanisms</div><BulletList items={c.adaptation_mechanisms} /></div>}
      {c?.reflection_sessions && (
        <div>
          <div className="text-xs font-semibold text-gray-700 mb-1">Reflection sessions</div>
          <KV k="Frequency" v={c.reflection_sessions.frequency} />
          <KV k="Process" v={c.reflection_sessions.process} />
          {c.reflection_sessions.participants?.length > 0 && (
            <div className="text-[13px] text-gray-700">Participants: {c.reflection_sessions.participants.join(', ')}</div>
          )}
        </div>
      )}
      {c?.feedback_loops?.length > 0 && <div><div className="text-xs font-semibold text-gray-700 mb-1">Feedback loops</div><BulletList items={c.feedback_loops} /></div>}
    </div>
  )
}

function RolesView({ roles }) {
  if (!roles?.length) return <p className="text-sm text-gray-400 italic">No roles defined.</p>
  return (
    <div className="space-y-2">
      {roles.map((r, i) => (
        <div key={i} className="border border-gray-100 rounded-lg p-3 text-sm">
          <div className="font-medium text-gray-900">{r.role}</div>
          <div className="text-[12px] text-gray-500 mb-1">{r.organization}</div>
          {r.responsibilities?.length > 0 && <BulletList items={r.responsibilities} />}
        </div>
      ))}
    </div>
  )
}

function BudgetView({ c, sources, onCitationClick }) {
  return (
    <div className="space-y-3 text-sm">
      <KV k="Total MEL Budget" v={<CitationLine value={c?.total_mel_budget} source={c?.budget_source} sources={sources} onCitationClick={onCitationClick} />} />
      {c?.breakdown?.length > 0 && (
        <div>
          <div className="text-xs font-semibold text-gray-700 mb-1">Breakdown</div>
          <div className="border border-gray-100 rounded-lg overflow-hidden">
            <table className="w-full text-[13px]">
              <thead className="bg-gray-50 text-gray-600 text-[11px] uppercase tracking-wider">
                <tr>
                  <th className="text-left px-3 py-2">Activity</th>
                  <th className="text-left px-3 py-2">Amount</th>
                  <th className="text-right px-3 py-2 w-16">%</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {c.breakdown.map((b, i) => (
                  <tr key={i}>
                    <td className="px-3 py-2 text-gray-800">{b.activity}</td>
                    <td className="px-3 py-2 text-gray-700"><CitationLine value={b.amount} source={b.amount_source} sources={sources} onCitationClick={onCitationClick} /></td>
                    <td className="px-3 py-2 text-right text-gray-600">{b.percentage != null ? `${Number(b.percentage).toFixed(0)}%` : ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

function RisksView({ risks }) {
  if (!risks?.length) return <p className="text-sm text-gray-400 italic">No risks defined.</p>
  return (
    <div className="space-y-2">
      {risks.map((r, i) => (
        <div key={i} className="border border-gray-100 rounded-lg p-3 text-sm">
          <div className="font-medium text-gray-900">{r.risk}</div>
          <div className="grid grid-cols-2 gap-x-4 text-[12px] text-gray-500 mt-1">
            <span>Impact: {r.impact}</span>
            <span>Probability: {r.probability}</span>
          </div>
          {r.mitigation_strategy && <div className="text-[13px] text-gray-700 mt-1.5"><span className="text-gray-500">Mitigation:</span> {r.mitigation_strategy}</div>}
        </div>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Right side chat panel
// ---------------------------------------------------------------------------

function ChatSidePanel({ plan, enabled, onSend, onClose }) {
  const [input, setInput] = useState('')
  const messages = plan?.chatHistory || []

  const submit = (e) => {
    e.preventDefault()
    if (!input.trim() || !enabled) return
    onSend(input.trim())
    setInput('')
  }

  return (
    <aside className="w-80 shrink-0 border-l border-gray-100 bg-white flex flex-col">
      <div className="px-4 py-3 border-b border-gray-100 flex items-center justify-between">
        <div>
          <div className="text-sm font-semibold text-gray-900">Iterate on plan</div>
          <div className="text-xs text-gray-500">Free-form follow-ups</div>
        </div>
        <button onClick={onClose} className="text-gray-400 hover:text-gray-600 text-lg leading-none">×</button>
      </div>
      <div className="flex-1 overflow-y-auto scrollbar-thin px-4 py-3 space-y-3">
        {!enabled && (
          <div className="text-xs text-gray-500 italic p-3 bg-amber-50 border border-amber-100 rounded-lg">
            Generate a plan first; then ask me to refine it.
          </div>
        )}
        {messages.length === 0 && enabled && (
          <div className="text-xs text-gray-400">
            <p className="font-semibold text-gray-600 mb-1">Try asking:</p>
            <ul className="list-disc list-outside ml-4 space-y-0.5">
              <li>Add disability disaggregation to outcome indicators</li>
              <li>Re-do the budget with a 7% MEL allocation</li>
              <li>Add a learning study on community health worker retention</li>
            </ul>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`text-sm ${m.role === 'user' ? 'text-gray-900' : 'text-gray-700'}`}>
            <div className={`text-[10px] uppercase tracking-wider mb-0.5 ${m.role === 'user' ? 'text-brand-green' : 'text-gray-400'}`}>
              {m.role}
            </div>
            <div className={`px-3 py-2 rounded-lg ${m.role === 'user' ? 'bg-brand-green/10' : 'bg-gray-50'}`}>
              {m.content}
            </div>
          </div>
        ))}
      </div>
      <form onSubmit={submit} className="px-3 py-3 border-t border-gray-100">
        <div className="flex items-center gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={!enabled}
            placeholder={enabled ? 'Ask for changes...' : 'Generate a plan first'}
            className={inputCls + ' flex-1'}
          />
          <button
            type="submit"
            disabled={!enabled || !input.trim()}
            className="p-2 rounded-lg bg-brand-green text-white disabled:opacity-40 hover:opacity-90"
          >
            <Icon d={ICON_SEND} size={16} />
          </button>
        </div>
      </form>
    </aside>
  )
}

// ---------------------------------------------------------------------------
// Sources drawer
// ---------------------------------------------------------------------------

function SourcesDrawer({ sources, highlightId, onClose }) {
  const kb = sources.filter(s => s.kind === 'kb')
  const web = sources.filter(s => s.kind === 'web')

  return (
    <div className="fixed inset-0 z-50 flex">
      <div className="flex-1 bg-black/30" onClick={onClose} />
      <div className="w-[420px] bg-white shadow-xl border-l border-gray-200 flex flex-col">
        <div className="px-4 py-3 border-b border-gray-100 flex items-center justify-between">
          <div className="text-sm font-semibold text-gray-900">Sources</div>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600 text-lg leading-none">×</button>
        </div>
        <div className="flex-1 overflow-y-auto scrollbar-thin px-4 py-3 space-y-4">
          {kb.length > 0 && (
            <div>
              <div className="text-xs font-semibold text-gray-700 mb-2 inline-flex items-center gap-1.5">
                <Icon d={ICON_BOOK} size={14} className="text-emerald-600" /> Knowledge base ({kb.length})
              </div>
              <div className="space-y-2">
                {kb.map(s => <SourceCard key={s.source_id} src={s} highlight={s.source_id === highlightId} />)}
              </div>
            </div>
          )}
          {web.length > 0 && (
            <div>
              <div className="text-xs font-semibold text-gray-700 mb-2 inline-flex items-center gap-1.5">
                <Icon d={ICON_GLOBE} size={14} className="text-sky-600" /> Web ({web.length})
              </div>
              <div className="space-y-2">
                {web.map(s => <SourceCard key={s.source_id} src={s} highlight={s.source_id === highlightId} />)}
              </div>
            </div>
          )}
          {sources.length === 0 && (
            <div className="text-xs text-gray-500 italic">No sources for this plan.</div>
          )}
        </div>
      </div>
    </div>
  )
}

function SourceCard({ src, highlight }) {
  return (
    <div className={`border rounded-lg p-3 text-sm ${highlight ? 'border-brand-green bg-brand-green/5' : 'border-gray-100'}`}>
      <div className="flex items-baseline gap-2 mb-1">
        <span className="text-[10px] font-mono text-gray-500">{src.source_id}</span>
        <span className="font-medium text-gray-900 text-[13px] line-clamp-2">{src.title || src.url || 'Untitled'}</span>
      </div>
      {src.snippet && <p className="text-[12px] text-gray-600 mb-1.5 line-clamp-3">{src.snippet}</p>}
      {src.url && (
        <a
          href={src.url}
          target="_blank"
          rel="noopener noreferrer"
          className="text-[11px] text-brand-green hover:underline inline-flex items-center gap-1"
        >
          <Icon d={src.kind === 'web' ? ICON_GLOBE : ICON_FILE} size={11} />
          Open {src.kind === 'web' ? 'page' : 'document'}
        </a>
      )}
    </div>
  )
}
