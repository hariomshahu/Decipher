import { useCallback, useEffect, useRef, useState } from 'react'
import {
  listDecfinderDocuments,
  searchDecfinderDocuments,
} from '../../services/api'

const PER_PAGE = 20

// ─── Icons ───

function IconSearch({ className = '' }) {
  return (
    <svg className={className} width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="11" cy="11" r="8"/>
      <line x1="21" y1="21" x2="16.65" y2="16.65"/>
    </svg>
  )
}

function IconX({ className = '' }) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>
    </svg>
  )
}

function IconExternal({ className = '' }) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M18 13v6a2 2 0 01-2 2H5a2 2 0 01-2-2V8a2 2 0 012-2h6"/>
      <polyline points="15 3 21 3 21 9"/>
      <line x1="10" y1="14" x2="21" y2="3"/>
    </svg>
  )
}

function IconDoc({ className = '' }) {
  return (
    <svg className={className} width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
      <polyline points="14 2 14 8 20 8"/>
    </svg>
  )
}

// ─── Helpers ───

const cacheKey = (page, useSearch, query, sort) =>
  `${useSearch ? 'search' : 'list'}|${page}|${useSearch ? (query || '') : ''}|${sort}`

const filterValid = (arr) =>
  Array.isArray(arr) ? arr.filter(v => v && String(v).toLowerCase() !== 'unknown') : []

const SORT_OPTIONS = [
  { id: 'relevance', label: 'Relevance' },
  { id: 'date_desc', label: 'Newest' },
  { id: 'date_asc', label: 'Oldest' },
  { id: 'title', label: 'Title A-Z' },
]

// ─── Main Component ───

export default function DecfinderPage() {
  const [documents, setDocuments] = useState([])
  const [pagination, setPagination] = useState({
    page: 1,
    per_page: PER_PAGE,
    total: 0,
    total_pages: 0,
  })

  const [searchQuery, setSearchQuery] = useState('')
  const [submittedQuery, setSubmittedQuery] = useState('')
  const [searchMode, setSearchMode] = useState(false)
  const [sort, setSort] = useState('relevance')

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const pageCacheRef = useRef(new Map())
  const prefetchControllersRef = useRef(new Map())
  const activeControllerRef = useRef(null)

  const cancelPrefetches = useCallback(() => {
    prefetchControllersRef.current.forEach(c => {
      try { c.abort() } catch { /* ignore */ }
    })
    prefetchControllersRef.current.clear()
  }, [])

  const prefetchPages = useCallback((currentPage, totalPages, useSearch, query, sortKey) => {
    cancelPrefetches()
    const targets = []
    for (let i = 1; i <= 3; i++) {
      const next = currentPage + i
      if (next <= totalPages) targets.push(next)
    }
    targets.forEach(pageNum => {
      const key = cacheKey(pageNum, useSearch, query, sortKey)
      if (pageCacheRef.current.has(key)) return
      const controller = new AbortController()
      prefetchControllersRef.current.set(pageNum, controller)
      ;(async () => {
        try {
          const data = useSearch
            ? await searchDecfinderDocuments({ query, page: pageNum, per_page: PER_PAGE, sort: sortKey, signal: controller.signal })
            : await listDecfinderDocuments({ page: pageNum, per_page: PER_PAGE, sort: sortKey, signal: controller.signal })
          if (data?.success) {
            pageCacheRef.current.set(key, {
              documents: data.documents || [],
              pagination: data.pagination || {},
            })
          }
        } catch (err) {
          if (err?.name !== 'AbortError') {
            console.warn(`Decfinder prefetch failed for page ${pageNum}:`, err)
          }
        } finally {
          prefetchControllersRef.current.delete(pageNum)
        }
      })()
    })
  }, [cancelPrefetches])

  const loadDocuments = useCallback(async (page, useSearch, query, sortKey, { skipCache = false } = {}) => {
    const key = cacheKey(page, useSearch, query, sortKey)

    if (!skipCache && pageCacheRef.current.has(key)) {
      const cached = pageCacheRef.current.get(key)
      setDocuments(cached.documents)
      setPagination(cached.pagination)
      setLoading(false)
      prefetchPages(page, cached.pagination.total_pages || 0, useSearch, query, sortKey)
      return
    }

    activeControllerRef.current?.abort()
    const controller = new AbortController()
    activeControllerRef.current = controller

    setLoading(true)
    setError('')

    try {
      const data = useSearch
        ? await searchDecfinderDocuments({ query, page, per_page: PER_PAGE, sort: sortKey, signal: controller.signal })
        : await listDecfinderDocuments({ page, per_page: PER_PAGE, sort: sortKey, signal: controller.signal })

      // Drop the result if a newer load (or unmount) superseded this one,
      // otherwise we'd flash empty/stale state between aborts in StrictMode
      // double-mount or fast user input.
      if (activeControllerRef.current !== controller) return

      if (!data?.success) {
        throw new Error(data?.error || 'Failed to load documents')
      }

      pageCacheRef.current.set(key, {
        documents: data.documents || [],
        pagination: data.pagination || {},
      })

      setDocuments(data.documents || [])
      setPagination(data.pagination || { page, per_page: PER_PAGE, total: 0, total_pages: 0 })

      prefetchPages(page, data.pagination?.total_pages || 0, useSearch, query, sortKey)
    } catch (err) {
      if (activeControllerRef.current !== controller) return
      if (err?.name !== 'AbortError') {
        setError(err.message || 'Failed to load documents')
      }
    } finally {
      // Only clear loading if we're still the active load. A superseded /
      // aborted request must not flip loading to false while the newer
      // request is still in-flight (would briefly show "No documents found").
      if (activeControllerRef.current === controller) {
        activeControllerRef.current = null
        setLoading(false)
      }
    }
  }, [prefetchPages])

  useEffect(() => {
    loadDocuments(1, false, '', sort, { skipCache: true })
    return () => {
      cancelPrefetches()
      activeControllerRef.current?.abort()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const handleSearch = (e) => {
    e.preventDefault()
    const q = searchQuery.trim()
    if (!q) return
    pageCacheRef.current.clear()
    cancelPrefetches()
    setSubmittedQuery(q)
    setSearchMode(true)
    loadDocuments(1, true, q, sort, { skipCache: true })
  }

  const clearSearch = () => {
    pageCacheRef.current.clear()
    cancelPrefetches()
    setSearchQuery('')
    setSubmittedQuery('')
    setSearchMode(false)
    loadDocuments(1, false, '', sort, { skipCache: true })
  }

  const handlePageChange = (newPage) => {
    if (newPage < 1 || (pagination.total_pages && newPage > pagination.total_pages)) return
    loadDocuments(newPage, searchMode, submittedQuery, sort)
  }

  const handleSortChange = (nextSort) => {
    if (nextSort === sort) return
    setSort(nextSort)
    pageCacheRef.current.clear()
    cancelPrefetches()
    loadDocuments(1, searchMode, submittedQuery, nextSort, { skipCache: true })
  }

  return (
    <div className="flex flex-col h-full">
      {error && <ErrorBanner error={error} onDismiss={() => setError('')} />}

      <div className="flex-1 overflow-y-auto scrollbar-thin px-4 py-6">
        <div className="max-w-5xl mx-auto">
          {/* Header */}
          <div className="mb-6">
            <h1 className="text-2xl font-semibold text-gray-900">Decfinder</h1>
            <p className="text-sm text-gray-500 mt-1">
              Discover and search USAID documents with AI-powered natural language search.
            </p>
          </div>

          {/* Search */}
          <form onSubmit={handleSearch} className="mb-4">
            <div className="flex gap-2">
              <div className="flex-1 relative">
                <IconSearch className="absolute left-4 top-1/2 -translate-y-1/2 text-gray-400" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                  placeholder="Search documents in natural language (e.g., 'health programs in Kenya 2023')"
                  className="w-full pl-12 pr-10 py-3 bg-white border border-gray-200 rounded-xl text-sm text-gray-900 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-brand-green/20 focus:border-brand-green/40 transition-all"
                />
                {(searchQuery || searchMode) && (
                  <button
                    type="button"
                    onClick={clearSearch}
                    className="absolute right-3 top-1/2 -translate-y-1/2 p-1 text-gray-400 hover:text-gray-700 hover:bg-gray-100 rounded-md transition"
                    title="Clear search"
                  >
                    <IconX />
                  </button>
                )}
              </div>
              <button
                type="submit"
                disabled={!searchQuery.trim()}
                className="px-5 py-3 text-white text-sm font-medium rounded-xl transition-opacity hover:opacity-90 disabled:opacity-40 disabled:cursor-not-allowed flex items-center gap-2"
                style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}
              >
                <IconSearch className="text-white" />
                <span className="hidden sm:inline">Search</span>
              </button>
            </div>
          </form>

          {/* Results header */}
          <div className="flex items-center justify-between mb-3 gap-3 flex-wrap">
            <div className="flex items-center gap-3 flex-wrap">
              <h2 className="text-sm font-semibold text-gray-700">
                {searchMode ? 'Search Results' : 'All Documents'}
              </h2>
              <div className="flex items-center gap-1">
                {SORT_OPTIONS.map(opt => {
                  const active = sort === opt.id
                  // In list-mode (no query) "relevance" is the same as title; visually
                  // disable to avoid pretending we ranked anything.
                  const disabled = !searchMode && opt.id === 'relevance'
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => !disabled && handleSortChange(opt.id)}
                      disabled={disabled}
                      className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition ${
                        active
                          ? 'bg-brand-green text-white border-brand-green'
                          : 'bg-white text-gray-600 border-gray-200 hover:bg-gray-50'
                      } ${disabled ? 'opacity-40 cursor-not-allowed' : ''}`}
                      title={disabled ? 'Run a search to sort by relevance' : `Sort by ${opt.label}`}
                    >
                      {opt.label}
                    </button>
                  )
                })}
              </div>
            </div>
            <p className="text-xs text-gray-400">
              {pagination.total > 0
                ? `Showing ${documents.length} of ${pagination.total.toLocaleString()} documents`
                : loading ? 'Loading…' : '0 results'}
            </p>
          </div>

          {/* Results list */}
          {loading ? (
            <div className="flex items-center justify-center py-20">
              <div className="animate-spin rounded-full h-8 w-8 border-2 border-brand-green border-t-transparent" />
            </div>
          ) : documents.length === 0 ? (
            <div className="text-center py-20 bg-white rounded-2xl border border-gray-100">
              <div className="w-14 h-14 rounded-2xl bg-gray-100 flex items-center justify-center mx-auto mb-4">
                <IconDoc className="text-gray-400 w-7 h-7" />
              </div>
              <h3 className="text-base font-medium text-gray-900 mb-1">No documents found</h3>
              <p className="text-sm text-gray-500">
                {searchMode ? 'Try a different search query.' : 'No documents available.'}
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {documents.map((doc, idx) => (
                <DocumentCard key={doc.id || doc.s3_key || idx} doc={doc} />
              ))}
            </div>
          )}

          {/* Pagination */}
          {!loading && pagination.total_pages > 1 && (
            <Pagination
              page={pagination.page}
              totalPages={pagination.total_pages}
              perPage={pagination.per_page}
              total={pagination.total}
              onChange={handlePageChange}
            />
          )}
        </div>
      </div>
    </div>
  )
}

// ─── Sub-components ───

function DocumentCard({ doc }) {
  const countries = filterValid(doc.countries)
  const sectors = filterValid(doc.sectors)
  const fiscalYears = filterValid(doc.fiscal_year)

  return (
    <div className="bg-white border border-gray-100 rounded-xl p-4 hover:border-brand-green/30 hover:shadow-sm transition-all">
      <div className="flex flex-col md:flex-row md:items-start gap-3">
        <div className="flex-1 min-w-0">
          <h3 className="text-base font-semibold text-gray-900 mb-1.5">{doc.title || 'Untitled'}</h3>
          {doc.snippet ? (
            <p
              className="text-sm text-gray-500 mb-3 line-clamp-2 [&_mark]:bg-amber-100 [&_mark]:text-gray-900 [&_mark]:px-0.5 [&_mark]:rounded"
              dangerouslySetInnerHTML={{ __html: doc.snippet }}
            />
          ) : doc.summary ? (
            <p className="text-sm text-gray-500 mb-3 line-clamp-2">{doc.summary}</p>
          ) : null}
          <div className="flex flex-wrap gap-1.5">
            {doc.region && doc.region !== 'unknown' && (
              <Chip color="blue">{doc.region}</Chip>
            )}
            {countries.length > 0 && (
              <Chip color="green">
                {countries.slice(0, 2).join(', ')}
                {countries.length > 2 ? ` +${countries.length - 2}` : ''}
              </Chip>
            )}
            {sectors.length > 0 && (
              <Chip color="amber">
                {sectors[0]}
                {sectors.length > 1 ? ` +${sectors.length - 1}` : ''}
              </Chip>
            )}
            {fiscalYears.length > 0 && (
              <Chip color="purple">FY {fiscalYears.join(', ')}</Chip>
            )}
            {doc.document_date && (
              <Chip color="gray">{doc.document_date}</Chip>
            )}
          </div>
        </div>
        {doc.url && (
          <a
            href={doc.url}
            target="_blank"
            rel="noopener noreferrer"
            className="shrink-0 inline-flex items-center justify-center gap-1.5 px-4 py-2 bg-brand-green text-white text-xs font-medium rounded-lg hover:bg-brand-green/90 transition whitespace-nowrap self-start"
          >
            <IconExternal className="text-white" />
            View Document
          </a>
        )}
      </div>
    </div>
  )
}

const CHIP_COLORS = {
  blue: 'bg-blue-50 text-blue-700 border border-blue-100',
  green: 'bg-emerald-50 text-emerald-700 border border-emerald-100',
  amber: 'bg-amber-50 text-amber-700 border border-amber-100',
  purple: 'bg-purple-50 text-purple-700 border border-purple-100',
  gray: 'bg-gray-50 text-gray-600 border border-gray-100',
}

function Chip({ children, color = 'gray' }) {
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium ${CHIP_COLORS[color]}`}>
      {children}
    </span>
  )
}

function Pagination({ page, totalPages, perPage, total, onChange }) {
  const startItem = (page - 1) * perPage + 1
  const endItem = Math.min(page * perPage, total)

  const pageItems = (() => {
    if (totalPages <= 7) {
      return Array.from({ length: totalPages }, (_, i) => i + 1)
    }
    const items = [1]
    let start = Math.max(2, page - 2)
    let end = Math.min(totalPages - 1, page + 2)
    if (page <= 3) end = Math.min(5, totalPages - 1)
    if (page >= totalPages - 2) start = Math.max(2, totalPages - 4)
    if (start > 2) items.push('…')
    for (let i = start; i <= end; i++) items.push(i)
    if (end < totalPages - 1) items.push('…')
    if (totalPages > 1) items.push(totalPages)
    return items
  })()

  const btnBase = 'px-3 py-1.5 text-xs font-medium rounded-lg transition'
  const btnIdle = 'border border-gray-200 text-gray-600 hover:bg-gray-50'
  const btnActive = 'bg-brand-green text-white border border-brand-green'
  const btnDisabled = 'opacity-40 cursor-not-allowed'

  return (
    <div className="mt-6 flex flex-col items-center gap-2">
      <div className="flex items-center gap-1.5 flex-wrap justify-center">
        <button
          onClick={() => onChange(page - 1)}
          disabled={page === 1}
          className={`${btnBase} ${btnIdle} ${page === 1 ? btnDisabled : ''}`}
        >
          Prev
        </button>
        {pageItems.map((item, idx) =>
          item === '…' ? (
            <span key={`ellipsis-${idx}`} className="px-1.5 text-xs text-gray-400">…</span>
          ) : (
            <button
              key={item}
              onClick={() => onChange(item)}
              className={`${btnBase} ${item === page ? btnActive : btnIdle}`}
            >
              {item}
            </button>
          )
        )}
        <button
          onClick={() => onChange(page + 1)}
          disabled={page >= totalPages}
          className={`${btnBase} ${btnIdle} ${page >= totalPages ? btnDisabled : ''}`}
        >
          Next
        </button>
      </div>
      {total > 0 && (
        <p className="text-xs text-gray-400">
          Showing {startItem.toLocaleString()}–{endItem.toLocaleString()} of {total.toLocaleString()} documents
        </p>
      )}
    </div>
  )
}

function ErrorBanner({ error, onDismiss }) {
  return (
    <div className="mx-4 mt-2 px-4 py-3 bg-red-50 border border-red-100 rounded-lg flex items-center gap-3 animate-fade-in">
      <svg className="w-4 h-4 text-red-500 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/>
      </svg>
      <span className="text-sm text-red-600 flex-1">{error}</span>
      <button onClick={onDismiss} className="text-red-400 hover:text-red-600 transition">
        <IconX />
      </button>
    </div>
  )
}
