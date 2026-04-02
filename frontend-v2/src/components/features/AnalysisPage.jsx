import { useState, useEffect, useRef, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  getAnalysisProjects,
  createAnalysisProject,
  getAnalysisProject,
  deleteAnalysisProject,
  getPresignedUploadUrls,
  confirmUpload,
  deleteAnalysisDocument,
  startIndexing as startIndexingApi,
  getIndexStatus,
  streamAnalysisQuery,
  getAnalysisConversations,
  getAnalysisConversation,
  deleteAnalysisConversation,
  renameAnalysisConversation,
} from '../../services/api'

// ─── Markdown components (light theme, matches v2 MessageBubble) ───

const mdComponents = {
  h1: ({ children }) => <h1 className="text-xl font-semibold text-gray-900 mt-4 mb-2 first:mt-0">{children}</h1>,
  h2: ({ children }) => <h2 className="text-lg font-semibold text-gray-900 mt-3.5 mb-1.5 first:mt-0">{children}</h2>,
  h3: ({ children }) => <h3 className="text-base font-semibold text-gray-900 mt-3 mb-1 first:mt-0">{children}</h3>,
  p: ({ children }) => <p className="text-[15px] leading-[1.7] text-gray-700 mb-2 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="list-disc list-outside ml-5 space-y-1 my-2">{children}</ul>,
  ol: ({ children }) => <ol className="list-decimal list-outside ml-5 space-y-1 my-2">{children}</ol>,
  li: ({ children }) => <li className="text-[15px] leading-[1.7] text-gray-700 pl-1">{children}</li>,
  pre: ({ children }) => <pre className="bg-gray-50 border border-gray-200 rounded-lg p-3 my-2 overflow-x-auto text-sm">{children}</pre>,
  code: ({ inline, children }) =>
    inline
      ? <code className="bg-gray-100 text-gray-800 px-1.5 py-0.5 rounded text-[13px] font-mono">{children}</code>
      : <code className="text-sm text-gray-800 font-mono">{children}</code>,
  a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer" className="text-brand-green hover:underline">{children}</a>,
  strong: ({ children }) => <strong className="font-semibold text-gray-900">{children}</strong>,
  blockquote: ({ children }) => <blockquote className="border-l-3 border-brand-green/30 pl-3 my-2 text-gray-600 italic">{children}</blockquote>,
  table: ({ children }) => <div className="overflow-x-auto my-3 rounded-lg border border-gray-200"><table className="min-w-full text-sm">{children}</table></div>,
  thead: ({ children }) => <thead className="bg-gray-50">{children}</thead>,
  tbody: ({ children }) => <tbody className="divide-y divide-gray-100">{children}</tbody>,
  tr: ({ children }) => <tr className="hover:bg-gray-50/50">{children}</tr>,
  th: ({ children }) => <th className="px-3 py-2 text-left text-xs font-semibold text-gray-600 uppercase tracking-wider">{children}</th>,
  td: ({ children }) => <td className="px-3 py-2 text-sm text-gray-700">{children}</td>,
}

// ─── Icons ───

function IconFolder({ className = '' }) {
  return (
    <svg className={className} width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M3 7v10a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-6l-2-2H5a2 2 0 00-2 2z"/>
    </svg>
  )
}

function IconDoc({ className = '' }) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
      <polyline points="14 2 14 8 20 8"/>
    </svg>
  )
}

function IconCheck({ className = '' }) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="20 6 9 17 4 12"/>
    </svg>
  )
}

function IconPlus({ className = '' }) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>
    </svg>
  )
}

function IconTrash({ className = '' }) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6m3 0V4a2 2 0 012-2h4a2 2 0 012 2v2"/>
    </svg>
  )
}

function IconUpload({ className = '' }) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>
    </svg>
  )
}

function IconBack({ className = '' }) {
  return (
    <svg className={className} width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="15 18 9 12 15 6"/>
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

function IconClock({ className = '' }) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>
    </svg>
  )
}

function IconSend({ className = '' }) {
  return (
    <svg className={className} width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/>
    </svg>
  )
}

function IconEdit({ className = '' }) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 013 3L7 19l-4 1 1-4L16.5 3.5z"/>
    </svg>
  )
}

function IconChevronRight({ className = '' }) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="9 18 15 12 9 6"/>
    </svg>
  )
}

function IconInfo({ className = '' }) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>
    </svg>
  )
}

function IconRefresh({ className = '' }) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="23 4 23 10 17 10"/><polyline points="1 20 1 14 7 14"/><path d="M3.51 9a9 9 0 0114.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0020.49 15"/>
    </svg>
  )
}

// ─── Main Component ───

export default function AnalysisPage() {
  const [view, setView] = useState('list')
  const [projects, setProjects] = useState([])
  const [currentProject, setCurrentProject] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  // New project modal
  const [showNewProject, setShowNewProject] = useState(false)
  const [newProjectName, setNewProjectName] = useState('')
  const [newProjectDesc, setNewProjectDesc] = useState('')
  const [creating, setCreating] = useState(false)

  // Upload
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState('')
  const fileInputRef = useRef(null)

  // Indexing
  const [indexing, setIndexing] = useState(false)
  const [indexProgress, setIndexProgress] = useState(null)

  // Chat / query
  const [query, setQuery] = useState('')
  const [querying, setQuerying] = useState(false)
  const [messages, setMessages] = useState([])
  const [thinkingSteps, setThinkingSteps] = useState([])
  const [docIndex, setDocIndex] = useState([])
  const [showDocIndex, setShowDocIndex] = useState(false)
  const [showUserGuide, setShowUserGuide] = useState(false)
  const [conversationId, setConversationId] = useState(null)
  const chatEndRef = useRef(null)
  const abortControllerRef = useRef(null)

  // History
  const [conversations, setConversations] = useState([])
  const [showHistory, setShowHistory] = useState(false)
  const [loadingHistory, setLoadingHistory] = useState(false)
  const [loadingConversation, setLoadingConversation] = useState(false)
  const [renamingConv, setRenamingConv] = useState(null)
  const [renameValue, setRenameValue] = useState('')

  // Collapsible doc panel
  const [docsCollapsed, setDocsCollapsed] = useState(window.innerWidth < 768)

  const generateConversationId = () => `conv-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`

  // ─── Data Loading ───

  const loadProjects = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = await getAnalysisProjects()
      setProjects(data.projects || [])
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { loadProjects() }, [loadProjects])

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, thinkingSteps])

  const openProject = useCallback(async (project) => {
    setLoading(true)
    setError('')
    setMessages([])
    setThinkingSteps([])
    setDocIndex([])
    setShowDocIndex(false)
    setConversationId(generateConversationId())
    try {
      const data = await getAnalysisProject(project.project_id)
      setCurrentProject(data)
      setView('project')
      loadConversations(data.project_id)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  const loadConversations = async (projectId) => {
    if (!projectId) return
    setLoadingHistory(true)
    try {
      const data = await getAnalysisConversations(projectId)
      setConversations(data.conversations || [])
    } catch {
      setConversations([])
    } finally {
      setLoadingHistory(false)
    }
  }

  const loadConversation = async (conv) => {
    if (!currentProject || !conv.conversation_id) return
    setLoadingConversation(true)
    setError('')
    try {
      const data = await getAnalysisConversation(currentProject.project_id, conv.conversation_id)
      setConversationId(conv.conversation_id)
      const history = data.history || []
      setMessages(history.map((msg, idx) => ({
        id: idx,
        role: msg.role,
        content: msg.content,
        timestamp: msg.timestamp || new Date().toISOString(),
      })))
      if (data.doc_index?.length > 0) setDocIndex(data.doc_index)
      setThinkingSteps([])
      setShowHistory(false)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoadingConversation(false)
    }
  }

  // ─── Project CRUD ───

  const handleCreateProject = async (e) => {
    e.preventDefault()
    if (!newProjectName.trim()) return
    setCreating(true)
    setError('')
    try {
      const project = await createAnalysisProject(newProjectName.trim(), newProjectDesc.trim())
      setProjects(prev => [project, ...prev])
      setNewProjectName('')
      setNewProjectDesc('')
      setShowNewProject(false)
      openProject(project)
    } catch (err) {
      setError(err.message)
    } finally {
      setCreating(false)
    }
  }

  const handleDeleteProject = async (projectId, e) => {
    if (e) e.stopPropagation()
    if (!confirm('Delete this project and all its documents? This cannot be undone.')) return
    try {
      await deleteAnalysisProject(projectId)
      setProjects(prev => prev.filter(p => p.project_id !== projectId))
      if (currentProject?.project_id === projectId) {
        setCurrentProject(null)
        setView('list')
      }
    } catch (err) {
      setError(err.message)
    }
  }

  // ─── Upload ───

  const handleFileUpload = async (e) => {
    const files = e.target.files
    if (!files?.length || !currentProject) return
    setUploading(true)
    setUploadProgress('Preparing upload...')
    setError('')
    try {
      const fileInfos = Array.from(files).map(f => ({
        filename: f.name,
        content_type: f.type || 'application/octet-stream',
      }))
      const { upload_urls } = await getPresignedUploadUrls(currentProject.project_id, fileInfos)

      const uploadedFiles = []
      for (let i = 0; i < files.length; i++) {
        setUploadProgress(`Uploading ${files[i].name} (${i + 1}/${files.length})...`)
        await fetch(upload_urls[i].upload_url, {
          method: 'PUT',
          body: files[i],
          headers: { 'Content-Type': files[i].type || 'application/octet-stream' },
        })
        uploadedFiles.push({
          doc_id: upload_urls[i].doc_id,
          filename: upload_urls[i].filename,
          s3_key: upload_urls[i].s3_key,
        })
      }

      setUploadProgress('Processing documents...')
      await confirmUpload(currentProject.project_id, uploadedFiles)
      await openProject(currentProject)
      setUploadProgress('')
    } catch (err) {
      setError(err.message)
    } finally {
      setUploading(false)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const handleDeleteDocument = async (docId) => {
    if (!confirm('Delete this document?')) return
    try {
      await deleteAnalysisDocument(currentProject.project_id, docId)
      await openProject(currentProject)
    } catch (err) {
      setError(err.message)
    }
  }

  // ─── Indexing ───

  const handleStartIndexing = async () => {
    if (!currentProject) return
    setIndexing(true)
    setIndexProgress({ status: 'starting', message: 'Starting indexing...' })
    setError('')
    try {
      const data = await startIndexingApi(currentProject.project_id)
      if (data.status === 'complete') {
        setIndexProgress({ status: 'complete', message: 'All documents already indexed' })
        setTimeout(() => { setIndexing(false); setIndexProgress(null) }, 2000)
        return
      }
      const taskId = data.task_id
      const pollStatus = async () => {
        try {
          const status = await getIndexStatus(currentProject.project_id, taskId)
          if (status.status === 'running') {
            const p = status.progress || {}
            setIndexProgress({
              status: 'running',
              message: `Indexing ${p.current_document || ''}...`,
              documentsComplete: p.documents_complete || 0,
              totalDocuments: p.total_documents || 0,
            })
            setTimeout(pollStatus, 2000)
          } else if (status.status === 'completed') {
            setIndexProgress({ status: 'complete', message: 'Indexing complete!' })
            await openProject(currentProject)
            setTimeout(() => { setIndexing(false); setIndexProgress(null) }, 2000)
          } else if (status.status === 'failed') {
            throw new Error(status.error || 'Indexing failed')
          } else {
            setTimeout(pollStatus, 2000)
          }
        } catch (err) {
          setError(err.message)
          setIndexing(false)
          setIndexProgress(null)
        }
      }
      setTimeout(pollStatus, 1000)
    } catch (err) {
      setError(err.message)
      setIndexing(false)
      setIndexProgress(null)
    }
  }

  // ─── Conversation Management ───

  const startNewChat = () => {
    setConversationId(generateConversationId())
    setMessages([])
    setThinkingSteps([])
    setDocIndex([])
    setShowDocIndex(false)
    setShowHistory(false)
  }

  const handleDeleteConversation = async (convId, e) => {
    if (e) e.stopPropagation()
    if (!confirm('Delete this conversation?')) return
    try {
      await deleteAnalysisConversation(currentProject.project_id, convId)
      setConversations(prev => prev.filter(c => c.conversation_id !== convId))
      if (conversationId === convId) startNewChat()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleRenameConversation = async (convId, newTitle) => {
    if (!newTitle?.trim()) { setRenamingConv(null); return }
    try {
      await renameAnalysisConversation(currentProject.project_id, convId, newTitle.trim())
      setConversations(prev => prev.map(c =>
        c.conversation_id === convId ? { ...c, title: newTitle.trim() } : c
      ))
      setRenamingConv(null)
      setRenameValue('')
    } catch (err) {
      setError(err.message)
    }
  }

  // ─── Query ───

  const cancelQuery = () => {
    abortControllerRef.current?.abort()
    abortControllerRef.current = null
    setQuerying(false)
    setThinkingSteps([])
  }

  const runQuery = async (e) => {
    e.preventDefault()
    if (!query.trim() || !currentProject) return
    const userMessage = query.trim()
    setQuery('')

    let currentConvId = conversationId
    if (!currentConvId) {
      currentConvId = generateConversationId()
      setConversationId(currentConvId)
    }

    setMessages(prev => [...prev, { role: 'user', content: userMessage }])
    setQuerying(true)
    setThinkingSteps([])
    setError('')

    abortControllerRef.current = new AbortController()
    let assistantMessage = ''

    try {
      await streamAnalysisQuery(
        currentProject.project_id,
        userMessage,
        currentConvId,
        (event) => {
          if (event.type === 'start') {
            setThinkingSteps(prev => [...prev, 'Starting analysis...'])
          } else if (event.type === 'intent') {
            const labels = {
              analytical: 'Mode: Structured Analysis',
              conversational: 'Mode: Conversational Explanation',
              direct: 'Mode: Direct Answer',
              utility: 'Mode: Utility/Formatting',
              reformat: 'Mode: Reformatting Previous Response',
            }
            setThinkingSteps(prev => [...prev, labels[event.intent] || `Query type: ${event.intent}`])
          } else if (event.type === 'searching') {
            setThinkingSteps(prev => [...prev, event.message])
          } else if (event.type === 'hyde') {
            setThinkingSteps(prev => [...prev, 'HyDE: Generated hypothetical answer for better retrieval'])
          } else if (event.type === 'thinking') {
            setThinkingSteps(prev => [...prev, event.step])
          } else if (event.type === 'doc_index') {
            if (event.documents?.length > 0) setDocIndex(event.documents)
          } else if (event.type === 'found') {
            setThinkingSteps(prev => [...prev, `Found ${event.chunks} relevant passages from ${event.documents?.length || 0} documents`])
          } else if (event.type === 'generating') {
            setThinkingSteps(prev => [...prev, event.message])
          } else if (event.type === 'content') {
            if (assistantMessage === '') setThinkingSteps([])
            assistantMessage += event.content
            setMessages(prev => {
              const updated = [...prev]
              const last = updated[updated.length - 1]
              if (last?.role === 'assistant') {
                last.content = assistantMessage
              } else {
                updated.push({ role: 'assistant', content: assistantMessage })
              }
              return updated
            })
          } else if (event.type === 'complete') {
            setThinkingSteps([])
            if (currentProject?.project_id) loadConversations(currentProject.project_id)
          } else if (event.type === 'error') {
            setError(event.error)
          }
        },
        abortControllerRef.current.signal,
      )
    } catch (err) {
      if (err.name === 'AbortError') {
        setMessages(prev => [...prev, { role: 'assistant', content: '_Query cancelled._' }])
      } else {
        setError(err.message)
        setMessages(prev => [...prev, { role: 'assistant', content: `Error: ${err.message}` }])
      }
    } finally {
      setQuerying(false)
      setThinkingSteps([])
      abortControllerRef.current = null
    }
  }

  const goBackToList = () => {
    setView('list')
    setCurrentProject(null)
    setMessages([])
    setDocIndex([])
    setShowDocIndex(false)
    setConversationId(null)
    setConversations([])
    setShowHistory(false)
  }

  // ─── Render: Project List ───

  if (view === 'list') {
    return (
      <div className="flex flex-col h-full">
        {/* Error banner */}
        {error && <ErrorBanner error={error} onDismiss={() => setError('')} />}

        <div className="flex-1 overflow-y-auto scrollbar-thin px-4 py-8">
          <div className="max-w-5xl mx-auto">
            {/* Header */}
            <div className="flex items-center justify-between mb-8">
              <div>
                <h1 className="text-2xl font-semibold text-gray-900">Document Analysis</h1>
                <p className="text-sm text-gray-500 mt-1">Upload documents and analyze them with AI</p>
              </div>
              <button
                onClick={() => setShowNewProject(true)}
                className="flex items-center gap-2 px-4 py-2.5 text-white text-sm font-medium rounded-lg transition-opacity hover:opacity-90"
                style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}
              >
                <IconPlus className="text-white" />
                New Project
              </button>
            </div>

            {/* New project modal */}
            {showNewProject && (
              <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
                <div className="bg-white rounded-2xl shadow-xl max-w-md w-full p-6 border border-gray-100 animate-fade-in">
                  <h2 className="text-lg font-semibold text-gray-900 mb-4">Create New Project</h2>
                  <form onSubmit={handleCreateProject} className="space-y-4">
                    <div>
                      <label className="block text-sm font-medium text-gray-700 mb-1">Project Name</label>
                      <input
                        type="text"
                        value={newProjectName}
                        onChange={e => setNewProjectName(e.target.value)}
                        placeholder="e.g., Climate Policy Analysis"
                        className="w-full px-4 py-2.5 bg-white border border-gray-200 rounded-lg text-sm text-gray-900 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-brand-green/20 focus:border-brand-green/40 transition-all"
                        autoFocus
                      />
                    </div>
                    <div>
                      <label className="block text-sm font-medium text-gray-700 mb-1">Description (optional)</label>
                      <textarea
                        value={newProjectDesc}
                        onChange={e => setNewProjectDesc(e.target.value)}
                        placeholder="What is this project about?"
                        rows={3}
                        className="w-full px-4 py-2.5 bg-white border border-gray-200 rounded-lg text-sm text-gray-900 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-brand-green/20 focus:border-brand-green/40 transition-all resize-none"
                      />
                    </div>
                    <div className="flex gap-3 pt-2">
                      <button
                        type="button"
                        onClick={() => setShowNewProject(false)}
                        className="flex-1 px-4 py-2.5 border border-gray-200 text-gray-700 rounded-lg hover:bg-gray-50 transition text-sm"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={creating || !newProjectName.trim()}
                        className="flex-1 px-4 py-2.5 bg-brand-green text-white rounded-lg hover:bg-brand-green/90 transition text-sm disabled:opacity-50"
                      >
                        {creating ? 'Creating...' : 'Create Project'}
                      </button>
                    </div>
                  </form>
                </div>
              </div>
            )}

            {/* Projects grid */}
            {loading ? (
              <div className="flex items-center justify-center py-20">
                <div className="animate-spin rounded-full h-8 w-8 border-2 border-brand-green border-t-transparent" />
              </div>
            ) : projects.length === 0 ? (
              <div className="text-center py-20 bg-white rounded-2xl border border-gray-100">
                <div className="w-16 h-16 rounded-2xl bg-brand-green/10 flex items-center justify-center mx-auto mb-4">
                  <IconDoc className="text-brand-green w-8 h-8" />
                </div>
                <h3 className="text-lg font-medium text-gray-900 mb-2">No projects yet</h3>
                <p className="text-sm text-gray-500 mb-6">Create your first project to start analyzing documents</p>
                <button
                  onClick={() => setShowNewProject(true)}
                  className="px-5 py-2.5 bg-brand-green text-white text-sm rounded-lg hover:bg-brand-green/90 transition"
                >
                  Create Project
                </button>
              </div>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {projects.map(project => (
                  <div
                    key={project.project_id}
                    onClick={() => openProject(project)}
                    className="bg-white rounded-xl border border-gray-100 p-5 hover:border-brand-green/30 hover:shadow-md transition-all cursor-pointer group"
                  >
                    <div className="flex items-start justify-between mb-3">
                      <div className="w-10 h-10 rounded-xl bg-brand-green/10 flex items-center justify-center">
                        <IconFolder className="text-brand-green" />
                      </div>
                      <button
                        onClick={e => handleDeleteProject(project.project_id, e)}
                        className="p-1.5 text-gray-300 hover:text-red-500 opacity-0 group-hover:opacity-100 transition-all rounded-lg hover:bg-red-50"
                      >
                        <IconTrash />
                      </button>
                    </div>
                    <h3 className="font-medium text-gray-900 mb-1 truncate">{project.name}</h3>
                    {project.description && (
                      <p className="text-sm text-gray-500 mb-3 line-clamp-2">{project.description}</p>
                    )}
                    <div className="flex items-center gap-4 text-xs text-gray-400">
                      <span className="flex items-center gap-1">
                        <IconDoc className="text-gray-300" />
                        {project.documents?.length || 0} docs
                      </span>
                      {project.index_stats?.indexed && (
                        <span className="flex items-center gap-1 text-brand-green">
                          <IconCheck />
                          Indexed
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    )
  }

  // ─── Render: Project Detail ───

  if (!currentProject) return null

  const documents = currentProject.documents || []
  const unindexedCount = documents.filter(d => !d.indexed).length
  const indexedCount = documents.filter(d => d.indexed).length

  return (
    <div className="flex flex-col h-full">
      {error && <ErrorBanner error={error} onDismiss={() => setError('')} />}

      {/* Project header */}
      <div className="flex items-center gap-3 px-4 py-3 border-b border-gray-100 shrink-0 bg-white">
        <button onClick={goBackToList} className="p-1.5 hover:bg-gray-100 rounded-lg transition">
          <IconBack className="text-gray-500" />
        </button>
        <div className="flex-1 min-w-0">
          <h1 className="text-base font-semibold text-gray-900 truncate">{currentProject.name}</h1>
          {currentProject.description && (
            <p className="text-xs text-gray-400 truncate">{currentProject.description}</p>
          )}
        </div>
      </div>

      {/* Two-column layout */}
      <div className="flex-1 flex gap-0 min-h-0 relative">
        {/* Left: Document Panel */}
        <div className={`
          ${docsCollapsed
            ? 'hidden md:flex w-12'
            : 'absolute md:relative inset-0 md:inset-auto z-20 md:z-auto w-full md:w-72 lg:w-80'
          }
          bg-white border-r border-gray-100 flex flex-col overflow-hidden transition-all duration-300 shrink-0
        `}>
          {docsCollapsed ? (
            <div className="hidden md:flex flex-col items-center py-4 h-full">
              <button
                onClick={() => setDocsCollapsed(false)}
                className="p-2 hover:bg-gray-50 rounded-lg transition mb-3"
                title="Show Documents"
              >
                <IconChevronRight className="text-gray-400" />
              </button>
              <div className="flex-1 flex flex-col items-center gap-2">
                <div className="w-8 h-8 rounded-lg bg-brand-green/10 flex items-center justify-center">
                  <IconDoc className="text-brand-green" />
                </div>
                <span className="text-[10px] text-gray-400 [writing-mode:vertical-lr] rotate-180">{documents.length} docs</span>
              </div>
            </div>
          ) : (
            <>
              {/* Header */}
              <div className="p-3 border-b border-gray-100 shrink-0">
                <div className="flex items-center justify-between mb-3">
                  <div className="flex items-center gap-2">
                    <button onClick={() => setDocsCollapsed(true)} className="p-1 hover:bg-gray-50 rounded transition md:block hidden">
                      <IconX className="text-gray-400" />
                    </button>
                    <button onClick={() => setDocsCollapsed(true)} className="p-1 hover:bg-gray-50 rounded transition md:hidden">
                      <IconX className="text-gray-400" />
                    </button>
                    <h2 className="text-sm font-semibold text-gray-900">Documents</h2>
                  </div>
                  <span className="text-xs text-gray-400">{documents.length} files</span>
                </div>
                <div className="flex gap-2">
                  {unindexedCount > 0 && (
                    <button
                      onClick={handleStartIndexing}
                      disabled={indexing}
                      className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 bg-brand-green text-white text-xs font-medium rounded-lg transition hover:bg-brand-green/90 disabled:opacity-50"
                    >
                      {indexing ? (
                        <>
                          <div className="animate-spin rounded-full h-3 w-3 border-2 border-white border-t-transparent" />
                          Indexing...
                        </>
                      ) : (
                        <>
                          <IconRefresh className="text-white" />
                          Index ({unindexedCount})
                        </>
                      )}
                    </button>
                  )}
                  <label className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 bg-gray-900 text-white text-xs font-medium rounded-lg transition hover:bg-gray-800 cursor-pointer">
                    <IconUpload className="text-white" />
                    Upload
                    <input
                      ref={fileInputRef}
                      type="file"
                      multiple
                      accept=".pdf,.docx,.txt"
                      onChange={handleFileUpload}
                      className="hidden"
                    />
                  </label>
                </div>
              </div>

              {/* Progress */}
              {(uploading || indexing) && (
                <div className="px-3 py-2.5 bg-brand-green/5 border-b border-brand-green/10 shrink-0">
                  <div className="flex items-center gap-2 text-xs">
                    <div className="animate-spin rounded-full h-3.5 w-3.5 border-2 border-brand-green border-t-transparent" />
                    <span className="text-brand-green truncate">
                      {uploadProgress || indexProgress?.message || 'Processing...'}
                    </span>
                  </div>
                  {indexProgress?.totalDocuments > 0 && (
                    <div className="mt-2 h-1.5 bg-gray-100 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-brand-green transition-all duration-300 rounded-full"
                        style={{ width: `${(indexProgress.documentsComplete / indexProgress.totalDocuments) * 100}%` }}
                      />
                    </div>
                  )}
                </div>
              )}

              {/* Document list */}
              <div className="flex-1 overflow-y-auto scrollbar-thin p-2">
                {documents.length === 0 ? (
                  <div className="text-center py-10 text-gray-400">
                    <IconDoc className="mx-auto mb-2 text-gray-300 w-8 h-8" />
                    <p className="text-sm">No documents yet</p>
                    <p className="text-xs text-gray-300 mt-1">Upload PDFs, DOCX, or TXT</p>
                  </div>
                ) : (
                  <div className="space-y-0.5">
                    {documents.map(doc => (
                      <div
                        key={doc.doc_id}
                        className="flex items-center gap-2 p-2 rounded-lg hover:bg-gray-50 transition group"
                      >
                        <div className={`w-7 h-7 rounded-lg shrink-0 flex items-center justify-center ${doc.indexed ? 'bg-brand-green/10' : 'bg-gray-100'}`}>
                          {doc.indexed
                            ? <IconCheck className="text-brand-green" />
                            : <IconDoc className="text-gray-400" />
                          }
                        </div>
                        <div className="flex-1 min-w-0">
                          <p className="text-sm font-medium text-gray-900 truncate">{doc.filename}</p>
                          <p className="text-[11px] text-gray-400">
                            {doc.num_pages || doc.page_count} pg{doc.indexed ? ` · ${doc.chunks_count || doc.chunk_count || 0} chunks` : ''}
                          </p>
                        </div>
                        <button
                          onClick={() => handleDeleteDocument(doc.doc_id)}
                          className="p-1 text-gray-300 hover:text-red-500 opacity-0 group-hover:opacity-100 transition shrink-0"
                        >
                          <IconX />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>

        {/* Right: Chat Panel */}
        <div className="flex-1 flex flex-col min-w-0 bg-[#F6F5F8]">
          {/* Chat header */}
          <div className="px-4 py-3 border-b border-gray-100 shrink-0 bg-white">
            <div className="flex items-center justify-between mb-2">
              <div className="flex-1 min-w-0">
                <h2 className="text-sm font-semibold text-gray-900">Ask Questions</h2>
                <p className="text-[11px] text-gray-400 mt-0.5">
                  {indexedCount > 0 ? `${indexedCount} docs ready` : 'Index docs first'}
                </p>
              </div>
              {docsCollapsed && (
                <button
                  onClick={() => setDocsCollapsed(false)}
                  className="md:hidden p-2 bg-gray-900 rounded-lg text-white"
                >
                  <IconDoc className="text-white" />
                </button>
              )}
            </div>

            {/* Action buttons */}
            <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5" style={{ scrollbarWidth: 'none' }}>
              <PillButton
                active={showHistory}
                onClick={() => setShowHistory(!showHistory)}
                icon={<IconClock />}
                label="History"
                badge={conversations.length > 0 ? conversations.length : null}
              />
              <PillButton onClick={startNewChat} icon={<IconPlus />} label="New" />
              <PillButton
                active={showUserGuide}
                onClick={() => setShowUserGuide(!showUserGuide)}
                icon={<IconInfo />}
                label="Guide"
              />
              {docIndex.length > 0 && (
                <PillButton
                  active={showDocIndex}
                  onClick={() => setShowDocIndex(!showDocIndex)}
                  icon={<IconDoc />}
                  label="Docs"
                />
              )}
            </div>

            {/* User Guide panel */}
            {showUserGuide && (
              <div className="mt-3 p-4 bg-gray-50 rounded-lg border border-gray-100 max-h-72 overflow-y-auto animate-fade-in">
                <h3 className="text-sm font-semibold text-brand-green mb-3">How Document Analysis Works</h3>
                <div className="space-y-3 text-xs text-gray-600">
                  <div>
                    <h4 className="font-medium text-gray-900 mb-1">Response Modes</h4>
                    <p className="text-gray-400 mb-2">The AI automatically detects what type of response you need:</p>
                    <ul className="space-y-1.5 ml-2">
                      <li><span className="text-brand-green font-medium">Structured Analysis</span> — summaries, key findings, comparisons</li>
                      <li><span className="text-brand-green font-medium">Conversational</span> — in-depth explanations in flowing prose</li>
                      <li><span className="text-brand-green font-medium">Direct Answer</span> — specific factual questions</li>
                      <li><span className="text-brand-green font-medium">Statistics</span> — numerical data, dollar amounts, percentages</li>
                      <li><span className="text-brand-green font-medium">Utility</span> — formatted lists and citations</li>
                    </ul>
                  </div>
                  <div>
                    <h4 className="font-medium text-gray-900 mb-1">Document Citations</h4>
                    <p className="text-gray-400">Responses include citations like [Doc 1], [Doc 2]. Click "Docs" to see which document each number refers to.</p>
                  </div>
                </div>
              </div>
            )}

            {/* Doc Index panel */}
            {showDocIndex && docIndex.length > 0 && (
              <div className="mt-3 p-3 bg-gray-50 rounded-lg border border-gray-100 animate-fade-in">
                <p className="text-xs font-medium text-brand-green mb-2">Document Reference Index</p>
                <div className="space-y-1 max-h-28 overflow-y-auto">
                  {docIndex.map(doc => (
                    <div key={doc.doc_id} className="flex items-center gap-2 text-xs">
                      <span className="w-8 text-brand-green font-mono font-medium">[{doc.num}]</span>
                      <span className="text-gray-600 truncate">{doc.name}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* History panel */}
            {showHistory && (
              <div className="mt-3 p-3 bg-white rounded-lg border border-gray-200 shadow-lg animate-fade-in relative">
                <div className="flex items-center justify-between mb-3">
                  <p className="text-xs font-medium text-gray-900">Conversation History</p>
                  <div className="flex items-center gap-2">
                    {loadingHistory && <div className="animate-spin rounded-full h-3 w-3 border-2 border-brand-green border-t-transparent" />}
                    <button onClick={() => setShowHistory(false)} className="p-1 text-gray-400 hover:text-gray-600 transition">
                      <IconX />
                    </button>
                  </div>
                </div>
                {conversations.length === 0 ? (
                  <div className="text-center py-4">
                    <p className="text-xs text-gray-400">No conversations yet</p>
                    <p className="text-[11px] text-gray-300 mt-1">Start chatting to create your first conversation</p>
                  </div>
                ) : (
                  <div className="space-y-1 max-h-48 overflow-y-auto">
                    {conversations.map(conv => (
                      <div
                        key={conv.conversation_id}
                        className={`group flex items-center gap-2 p-2 rounded-lg transition ${
                          conversationId === conv.conversation_id
                            ? 'bg-brand-green/5 border border-brand-green/20'
                            : 'hover:bg-gray-50 border border-transparent'
                        }`}
                      >
                        {renamingConv === conv.conversation_id ? (
                          <form
                            className="flex-1 flex gap-1"
                            onSubmit={e => { e.preventDefault(); handleRenameConversation(conv.conversation_id, renameValue) }}
                          >
                            <input
                              type="text"
                              value={renameValue}
                              onChange={e => setRenameValue(e.target.value)}
                              className="flex-1 px-2 py-1 text-xs bg-white border border-brand-green/40 rounded text-gray-900 focus:outline-none"
                              autoFocus
                              onBlur={() => handleRenameConversation(conv.conversation_id, renameValue)}
                              onKeyDown={e => e.key === 'Escape' && setRenamingConv(null)}
                            />
                          </form>
                        ) : (
                          <div className="flex-1 min-w-0 cursor-pointer" onClick={() => loadConversation(conv)}>
                            <p className={`text-xs font-medium truncate ${
                              conversationId === conv.conversation_id ? 'text-brand-green' : 'text-gray-700'
                            }`}>
                              {conv.title?.substring(0, 50) || 'Untitled conversation'}
                              {conv.title?.length > 50 && '...'}
                            </p>
                            <p className="text-[10px] text-gray-400 mt-0.5">
                              {conv.message_count || 0} messages · {new Date(conv.updated_at || conv.created_at).toLocaleDateString()}
                            </p>
                          </div>
                        )}
                        <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition shrink-0">
                          <button
                            onClick={e => { e.stopPropagation(); setRenamingConv(conv.conversation_id); setRenameValue(conv.title || '') }}
                            className="p-1 text-gray-300 hover:text-brand-green"
                            title="Rename"
                          >
                            <IconEdit />
                          </button>
                          <button
                            onClick={e => handleDeleteConversation(conv.conversation_id, e)}
                            className="p-1 text-gray-300 hover:text-red-500"
                            title="Delete"
                          >
                            <IconTrash />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
                {loadingConversation && (
                  <div className="absolute inset-0 bg-white/80 flex items-center justify-center rounded-lg">
                    <div className="flex items-center gap-2 text-sm text-brand-green">
                      <div className="animate-spin rounded-full h-4 w-4 border-2 border-brand-green border-t-transparent" />
                      Loading...
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto scrollbar-thin px-4 py-4 space-y-4">
            {messages.length === 0 && indexedCount > 0 && (
              <div className="text-center py-16 animate-fade-in">
                <div className="w-14 h-14 rounded-2xl bg-brand-green/10 flex items-center justify-center mx-auto mb-4">
                  <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#00A17D" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>
                  </svg>
                </div>
                <h3 className="text-lg font-medium text-gray-900 mb-2">Ready to analyze</h3>
                <p className="text-sm text-gray-500 max-w-md mx-auto">
                  Ask questions about your documents and get AI-powered insights with citations.
                </p>
                <div className="mt-6 flex flex-wrap justify-center gap-2">
                  {['What are the main themes?', 'Summarize key findings', 'Compare positions'].map(q => (
                    <button
                      key={q}
                      onClick={() => setQuery(q)}
                      className="px-3 py-2 text-xs font-medium text-gray-600 bg-white border border-gray-200 rounded-xl hover:border-brand-green/30 hover:text-brand-green transition-all"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.length === 0 && indexedCount === 0 && (
              <div className="text-center py-16 text-gray-400">
                <IconDoc className="mx-auto mb-3 text-gray-300 w-10 h-10" />
                <p className="font-medium text-gray-500">No indexed documents</p>
                <p className="text-sm mt-1 text-gray-400">Upload and index documents first</p>
              </div>
            )}

            {messages.map((msg, idx) => (
              <div key={idx} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'} animate-fade-in`}>
                <div className={`max-w-[85%] rounded-2xl px-4 py-3 ${
                  msg.role === 'user'
                    ? 'text-gray-900'
                    : 'w-full'
                }`} style={msg.role === 'user' ? { backgroundColor: '#E9E9E980' } : { backgroundColor: '#FFFFFF' }}>
                  {msg.role === 'user' ? (
                    <p className="text-[15px] leading-[1.6] whitespace-pre-wrap">{msg.content}</p>
                  ) : (
                    <div className="text-gray-700">
                      <ReactMarkdown components={mdComponents} remarkPlugins={[remarkGfm]}>{msg.content}</ReactMarkdown>
                    </div>
                  )}
                </div>
              </div>
            ))}

            {/* Thinking steps */}
            {thinkingSteps.length > 0 && (
              <div className="flex justify-start animate-fade-in">
                <div className="max-w-[85%] bg-white rounded-2xl px-5 py-4 border border-gray-100">
                  <div className="space-y-2">
                    {thinkingSteps.map((step, i) => (
                      <div key={i} className="flex items-start gap-3">
                        <div className="flex flex-col items-center">
                          <div className={`w-1.5 h-1.5 rounded-full mt-1.5 ${
                            i === thinkingSteps.length - 1 ? 'bg-brand-green animate-pulse' : 'bg-gray-300'
                          }`} />
                          {i < thinkingSteps.length - 1 && <div className="w-px h-5 bg-gray-200 mt-0.5" />}
                        </div>
                        <p className="text-xs text-gray-500 leading-relaxed">{step}</p>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}

            <div ref={chatEndRef} />
          </div>

          {/* Input */}
          <div className="px-4 py-3 border-t border-gray-100 shrink-0 bg-white">
            <form onSubmit={runQuery} className="flex gap-2">
              <input
                type="text"
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder={indexedCount > 0 ? 'Ask about your documents...' : 'Index documents first...'}
                className="flex-1 px-4 py-3 bg-white border border-gray-200 rounded-xl text-sm text-gray-900 placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-brand-green/20 focus:border-brand-green/40 transition-all disabled:opacity-50"
                disabled={querying || indexedCount === 0}
              />
              {querying ? (
                <button
                  type="button"
                  onClick={cancelQuery}
                  className="px-4 py-3 bg-red-500 hover:bg-red-600 text-white rounded-xl transition flex items-center justify-center"
                  title="Cancel query"
                >
                  <IconX className="text-white" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!query.trim() || indexedCount === 0}
                  className="px-4 py-3 bg-brand-green hover:bg-brand-green/90 text-white rounded-xl transition disabled:opacity-40 disabled:cursor-not-allowed flex items-center justify-center"
                >
                  <IconSend className="text-white" />
                </button>
              )}
            </form>
          </div>
        </div>
      </div>
    </div>
  )
}

// ─── Shared Sub-components ───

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

function PillButton({ active, onClick, icon, label, badge }) {
  return (
    <button
      onClick={onClick}
      className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg transition whitespace-nowrap shrink-0 ${
        active
          ? 'bg-brand-green/10 text-brand-green border border-brand-green/20'
          : 'bg-gray-50 text-gray-500 hover:bg-gray-100 border border-gray-100'
      }`}
    >
      {icon}
      <span className="hidden sm:inline">{label}</span>
      {badge != null && (
        <span className="px-1.5 py-0.5 bg-brand-green/10 text-brand-green rounded text-[10px] font-medium leading-none">
          {badge}
        </span>
      )}
    </button>
  )
}
