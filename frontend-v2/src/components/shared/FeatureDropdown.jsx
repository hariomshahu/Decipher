import { useState, useRef, useEffect } from 'react'

const FEATURES = [
  {
    id: 'chat',
    label: 'Chat',
    description: 'Ask questions about USAID documents',
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"/>
      </svg>
    ),
  },
  {
    id: 'statistics',
    label: 'Statistics',
    description: 'View data analytics and insights',
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <line x1="18" y1="20" x2="18" y2="10"/>
        <line x1="12" y1="20" x2="12" y2="4"/>
        <line x1="6" y1="20" x2="6" y2="14"/>
      </svg>
    ),
  },
  {
    id: 'decfinder',
    label: 'Decfinder',
    description: 'Search and explore documents',
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="11" cy="11" r="8"/>
        <line x1="21" y1="21" x2="16.65" y2="16.65"/>
      </svg>
    ),
  },
  {
    id: 'mel-agent',
    label: 'MEL Agent',
    description: 'Monitoring, evaluation & learning',
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
        <polyline points="14 2 14 8 20 8"/>
        <line x1="16" y1="13" x2="8" y2="13"/>
        <line x1="16" y1="17" x2="8" y2="17"/>
        <polyline points="10 9 9 9 8 9"/>
      </svg>
    ),
  },
  {
    id: 'far-agent',
    label: 'FAR Agent',
    description: 'Federal acquisition regulation compliance',
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
      </svg>
    ),
  },
  {
    id: 'analysis',
    label: 'Analysis',
    description: 'Deep document analysis tools',
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>
      </svg>
    ),
  },
  {
    id: 'evidence',
    label: 'Evidence',
    description: 'Evidence tracing and verification',
    icon: (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        <path d="M2 3h6a4 4 0 014 4v14a3 3 0 00-3-3H2z"/>
        <path d="M22 3h-6a4 4 0 00-4 4v14a3 3 0 013-3h7z"/>
      </svg>
    ),
  },
]

export { FEATURES }

const ENABLED_FEATURES = new Set(['chat', 'analysis', 'decfinder', 'mel-agent'])

export default function FeatureDropdown({ activeFeature, onSelectFeature }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)

  const current = FEATURES.find(f => f.id === activeFeature) || FEATURES[0]

  useEffect(() => {
    const handler = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false)
    }
    if (open) document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [open])

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen(!open)}
        className="flex items-center gap-1.5 text-sm font-medium text-gray-700 hover:text-gray-900 transition-colors"
      >
        <span>{current.label}</span>
        <svg
          width="14" height="14" viewBox="0 0 24 24"
          fill="none" stroke="currentColor" strokeWidth="2"
          strokeLinecap="round" strokeLinejoin="round"
          className={`transition-transform ${open ? 'rotate-180' : ''}`}
        >
          <polyline points="6 9 12 15 18 9"/>
        </svg>
      </button>

      {open && (
        <div className="absolute top-full left-0 mt-2 w-72 bg-white rounded-xl shadow-xl border border-gray-100 py-2 z-50 animate-fade-in">
          {FEATURES.map(feature => {
            const isDisabled = !ENABLED_FEATURES.has(feature.id)
            return (
              <button
                key={feature.id}
                onClick={() => { if (!isDisabled) { onSelectFeature(feature.id); setOpen(false) } }}
                className={`w-full flex items-start gap-3 px-4 py-2.5 text-left transition-colors ${
                  isDisabled
                    ? 'cursor-default'
                    : feature.id === activeFeature
                      ? 'bg-gray-50'
                      : 'hover:bg-gray-50'
                }`}
              >
                <span className={`mt-0.5 shrink-0 ${isDisabled ? 'text-gray-300' : feature.id === activeFeature ? 'text-brand-green' : 'text-gray-400'}`}>
                  {feature.icon}
                </span>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className={`text-sm font-medium ${isDisabled ? 'text-gray-400' : feature.id === activeFeature ? 'text-gray-900' : 'text-gray-700'}`}>
                      {feature.label}
                    </span>
                    {isDisabled && (
                      <span className="text-[9px] font-medium text-gray-400 border border-gray-200 rounded-full px-1.5 py-0.5 leading-none">
                        Coming Soon
                      </span>
                    )}
                    {!isDisabled && feature.id === activeFeature && (
                      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#00A17D" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                        <polyline points="20 6 9 17 4 12"/>
                      </svg>
                    )}
                  </div>
                  <p className={`text-xs mt-0.5 truncate ${isDisabled ? 'text-gray-300' : 'text-gray-400'}`}>{feature.description}</p>
                </div>
              </button>
            )
          })}
        </div>
      )}
    </div>
  )
}
