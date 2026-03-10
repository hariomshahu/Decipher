import { useState, useRef, useEffect, useCallback } from 'react'
import { streamChatMessage, uploadFile } from '../../services/api'
import ChatInput from './ChatInput'
import MessageBubble from './MessageBubble'
import FeatureDropdown from '../shared/FeatureDropdown'
import jsPDF from 'jspdf'

function DecipherLogo({ size = 24 }) {
  return <img src="/Decipher_fav_icon.svg" alt="DECipher" width={size} height={size} />
}

function TitleDropdown({ title, onDownloadLast, onDownloadAll, onRename, onDelete }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)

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
        className="flex items-center gap-1.5 text-sm font-medium text-gray-900 hover:text-gray-700 transition-colors max-w-[400px]"
      >
        <span className="truncate">{title}</span>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={`shrink-0 transition-transform ${open ? 'rotate-180' : ''}`}>
          <polyline points="6 9 12 15 18 9"/>
        </svg>
      </button>

      {open && (
        <div className="absolute top-full mt-2 w-72 bg-white rounded-2xl shadow-lg border border-gray-100 p-2 z-50" style={{ left: '50%', marginLeft: '-9rem', animation: 'fade-in 0.3s ease-out' }}>
          <button
            onClick={() => { onDownloadLast(); setOpen(false) }}
            className="w-full flex items-center gap-3 px-3 py-3 text-sm text-gray-800 rounded-xl transition-colors hover:[background-color:#F6F5F8]"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/>
              <polyline points="7 10 12 15 17 10"/>
              <line x1="12" y1="15" x2="12" y2="3"/>
            </svg>
            Download Last Exchange
          </button>
          <button
            onClick={() => { onDownloadAll(); setOpen(false) }}
            className="w-full flex items-center gap-3 px-3 py-3 text-sm text-gray-800 rounded-xl transition-colors hover:[background-color:#F6F5F8]"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
              <polyline points="14 2 14 8 20 8"/>
              <line x1="16" y1="13" x2="8" y2="13"/>
              <line x1="16" y1="17" x2="8" y2="17"/>
              <polyline points="10 9 9 9 8 9"/>
            </svg>
            Download Full Conversation
          </button>
          <button
            onClick={() => { onRename(); setOpen(false) }}
            className="w-full flex items-center gap-3 px-3 py-3 text-sm text-gray-800 rounded-xl transition-colors hover:[background-color:#F6F5F8]"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 20h9"/>
              <path d="M16.5 3.5a2.121 2.121 0 013 3L7 19l-4 1 1-4L16.5 3.5z"/>
            </svg>
            Rename
          </button>
          <button
            onClick={() => { onDelete(); setOpen(false) }}
            className="w-full flex items-center gap-3 px-3 py-3 text-sm text-gray-800 rounded-xl transition-colors hover:[background-color:#F6F5F8]"
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="3 6 5 6 21 6"/>
              <path d="M19 6v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6m3 0V4a2 2 0 012-2h4a2 2 0 012 2v2"/>
              <line x1="10" y1="11" x2="10" y2="17"/>
              <line x1="14" y1="11" x2="14" y2="17"/>
            </svg>
            Delete
          </button>
        </div>
      )}
    </div>
  )
}

function LoadingDots() {
  return (
    <div className="flex justify-start animate-fade-in">
      <div className="flex items-center gap-1.5 px-4 py-3">
        <div className="dot-pulse flex gap-1">
          <span className="w-1.5 h-1.5 bg-gray-400 rounded-full" />
          <span className="w-1.5 h-1.5 bg-gray-400 rounded-full" />
          <span className="w-1.5 h-1.5 bg-gray-400 rounded-full" />
        </div>
      </div>
    </div>
  )
}

function FollowUpQuestions({ questions, onSelect }) {
  if (!questions?.length) return null
  return (
    <div className="flex justify-start mt-2 animate-fade-in">
      <div className="max-w-[680px] w-full">
        <p className="text-xs text-gray-400 mb-2">Suggested follow-ups</p>
        <div className="flex flex-wrap gap-2">
          {questions.map((q, idx) => (
            <button
              key={idx}
              onClick={() => onSelect(q)}
              className="text-xs px-3 py-2 bg-white border border-gray-200 text-gray-600 rounded-xl hover:border-gray-300 hover:bg-gray-50 transition-all"
            >
              {q}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

export default function ChatView({ conversationId, title, onTitleUpdate, sidebarOpen, onToggleSidebar, activeFeature = 'chat', onSelectFeature }) {
  const [messages, setMessages] = useState([])
  const [isLoading, setIsLoading] = useState(false)
  const [statusSteps, setStatusSteps] = useState([])
  const [statusStepsByMessage, setStatusStepsByMessage] = useState({})
  const [uploadedFiles, setUploadedFiles] = useState([])
  const [isUploading, setIsUploading] = useState(false)
  const messagesEndRef = useRef(null)
  const currentMsgIdRef = useRef(null)

  const scrollToBottom = useCallback(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [])

  useEffect(() => {
    setMessages([])
    setStatusSteps([])
    setStatusStepsByMessage({})
    setUploadedFiles([])
    setIsLoading(false)
    currentMsgIdRef.current = null
  }, [conversationId])

  useEffect(() => {
    if (messages.length > 0 || statusSteps.length > 0) {
      scrollToBottom()
    }
  }, [messages, statusSteps, scrollToBottom])

  const handleFileUpload = async (file) => {
    const maxSize = 10 * 1024 * 1024
    if (file.size > maxSize) {
      alert('File too large. Maximum size is 10MB.')
      return
    }

    const ext = file.name.split('.').pop()?.toLowerCase()
    if (!['pdf', 'docx', 'txt'].includes(ext)) {
      alert('Unsupported file type. Please use PDF, DOCX, or TXT.')
      return
    }

    setIsUploading(true)
    try {
      const result = await uploadFile(file)
      if (result.success) {
        setUploadedFiles(prev => [...prev, result.file])
        setMessages(prev => [...prev, {
          role: 'system',
          content: `File uploaded: ${result.file.filename}`,
          timestamp: new Date(),
        }])
      } else {
        throw new Error(result.error || 'Upload failed')
      }
    } catch (err) {
      alert(err.message || 'Failed to upload file.')
    } finally {
      setIsUploading(false)
    }
  }

  const handleRemoveFile = (idx) => {
    const file = uploadedFiles[idx]
    setUploadedFiles(prev => prev.filter((_, i) => i !== idx))
    setMessages(prev => [...prev, {
      role: 'system',
      content: `File removed: ${file.filename}`,
      timestamp: new Date(),
    }])
  }

  const handleSend = async (text) => {
    const msgId = Date.now().toString()
    currentMsgIdRef.current = msgId

    const userMessage = {
      role: 'user',
      content: text,
      timestamp: new Date(),
      id: msgId,
    }

    setMessages(prev => [...prev, userMessage])
    setIsLoading(true)
    setStatusSteps([])
    setStatusStepsByMessage(prev => ({ ...prev, [msgId]: [] }))

    if (!title && messages.length === 0) {
      onTitleUpdate(text.length > 50 ? text.substring(0, 50) + '...' : text)
    }

    const conversationHistory = messages
      .filter(m => m.role === 'user' || m.role === 'assistant')
      .map(m => ({ role: m.role, content: m.content }))

    try {
      await streamChatMessage(text, conversationHistory, uploadedFiles, (event) => {
        if (event.type === 'status') {
          const id = currentMsgIdRef.current
          setStatusSteps(prev => prev.includes(event.message) ? prev : [...prev, event.message])
          if (id) {
            setStatusStepsByMessage(prev => {
              const current = prev[id] || []
              return current.includes(event.message) ? prev : { ...prev, [id]: [...current, event.message] }
            })
          }
        } else if (event.type === 'answer') {
          const id = currentMsgIdRef.current
          setMessages(prev => [...prev, {
            role: 'assistant',
            content: event.content,
            sources: event.sources || [],
            timestamp: new Date(),
            relatedMessageId: id,
            followupQuestions: [],
          }])
          setStatusSteps([])
          setIsLoading(false)
          currentMsgIdRef.current = null
        } else if (event.type === 'followup_questions') {
          setMessages(prev => {
            const updated = [...prev]
            const last = updated.length - 1
            if (last >= 0 && updated[last].role === 'assistant') {
              updated[last] = { ...updated[last], followupQuestions: event.questions || [] }
            }
            return updated
          })
        } else if (event.type === 'error') {
          setMessages(prev => [...prev, {
            role: 'error',
            content: event.message,
            timestamp: new Date(),
          }])
          setStatusSteps([])
          setIsLoading(false)
        } else if (event.type === 'done') {
          setIsLoading(false)
          setStatusSteps([])
        }
      })
    } catch (err) {
      setMessages(prev => [...prev, {
        role: 'error',
        content: err.message || 'An unexpected error occurred.',
        timestamp: new Date(),
      }])
      setIsLoading(false)
      setStatusSteps([])
    }
  }

  const downloadPDF = (lastOnly = false) => {
    if (messages.length === 0) return

    let toDownload = messages.filter(m => m.role !== 'system')
    if (lastOnly) {
      let lastUserIdx = -1
      for (let i = toDownload.length - 1; i >= 0; i--) {
        if (toDownload[i].role === 'user') { lastUserIdx = i; break }
      }
      if (lastUserIdx >= 0) toDownload = toDownload.slice(lastUserIdx)
    }

    const doc = new jsPDF()
    const margin = 20
    const pageW = doc.internal.pageSize.getWidth()
    const maxW = pageW - 2 * margin
    let y = margin

    doc.setFontSize(16)
    doc.setTextColor(0, 161, 125)
    doc.setFont('helvetica', 'bold')
    doc.text('DECipher Conversation', margin, y)
    y += 8

    doc.setFontSize(9)
    doc.setTextColor(120, 120, 120)
    doc.setFont('helvetica', 'normal')
    doc.text(`Generated: ${new Date().toLocaleString()}`, margin, y)
    y += 8

    doc.setDrawColor(0, 161, 125)
    doc.setLineWidth(0.5)
    doc.line(margin, y, pageW - margin, y)
    y += 6

    toDownload.forEach((msg) => {
      if (y > doc.internal.pageSize.getHeight() - margin - 20) {
        doc.addPage()
        y = margin
      }

      doc.setFontSize(11)
      doc.setFont('helvetica', 'bold')
      doc.setTextColor(msg.role === 'user' ? 0 : 0, msg.role === 'user' ? 161 : 100, msg.role === 'user' ? 125 : 100)
      doc.text(msg.role === 'user' ? 'You:' : 'DECipher:', margin, y)
      y += 6

      doc.setFontSize(10)
      doc.setFont('helvetica', 'normal')
      doc.setTextColor(60, 60, 60)
      const clean = msg.content
        .replace(/\*\*(.*?)\*\*/g, '$1')
        .replace(/\*(.*?)\*/g, '$1')
        .replace(/`([^`]+)`/g, '$1')
        .replace(/#{1,6}\s+/g, '')
      const lines = doc.splitTextToSize(clean, maxW)
      lines.forEach(line => {
        if (y > doc.internal.pageSize.getHeight() - margin) {
          doc.addPage()
          y = margin
        }
        doc.text(line, margin, y)
        y += 5
      })
      y += 4
    })

    doc.save(`decipher-${lastOnly ? 'exchange' : 'conversation'}-${new Date().toISOString().split('T')[0]}.pdf`)
  }

  const hasMessages = messages.some(m => m.role !== 'system')

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <header className="relative z-50 flex items-center px-4 h-14 border-b border-gray-100 shrink-0" style={{ backgroundColor: '#F6F5F8' }}>
        {/* Left: logo + feature dropdown */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <DecipherLogo size={24} />
            <span className="text-base font-semibold text-gray-900 tracking-tight">DECipher</span>
          </div>
          <div className="h-5 w-px bg-gray-200" />
          <FeatureDropdown activeFeature={activeFeature} onSelectFeature={onSelectFeature} />
        </div>

        {/* Center: conversation title dropdown (when active) */}
        {title && (
          <div className="absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2">
            <TitleDropdown
              title={title}
              onDownloadLast={() => downloadPDF(true)}
              onDownloadAll={() => downloadPDF(false)}
              onRename={() => {
                const newTitle = prompt('Rename conversation:', title)
                if (newTitle?.trim()) onTitleUpdate(newTitle.trim())
              }}
              onDelete={() => {
                if (confirm('Delete this conversation?')) {
                  setMessages([])
                  onTitleUpdate(null)
                }
              }}
            />
          </div>
        )}

        {/* Right: upgrade button */}
        <button
          className="ml-auto px-5 py-2 text-white text-sm font-normal rounded-lg hover:opacity-90 transition-opacity"
          style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}
        >
          Upgrade to Plus
        </button>
      </header>

      {!hasMessages ? (
        /* Empty state: logo + text + input centered together */
        <div className="flex-1 flex flex-col items-center justify-center">
          <div className="flex items-center mb-6">
            <DecipherLogo size={40} />
            <h2 className="text-lg font-medium text-gray-900 ml-3">Find the answer, skip the search</h2>
          </div>
          <div className="w-full">
            <ChatInput
              onSend={handleSend}
              onFileUpload={handleFileUpload}
              isLoading={isLoading}
              isUploading={isUploading}
              uploadedFiles={uploadedFiles}
              onRemoveFile={handleRemoveFile}
            />
          </div>
        </div>
      ) : (
        <>
          {/* Messages area */}
          <div className="relative flex-1 overflow-hidden">
            <div className="h-full overflow-y-auto scrollbar-thin">
              <div className="max-w-[720px] mx-auto px-4 py-6 space-y-5">
                {messages.map((msg, idx) => {
                  const msgId = msg.id || msg.relatedMessageId
                  const steps = msgId ? statusStepsByMessage[msgId] : null
                  const isCurrentUser = msg.role === 'user' && msg.id === currentMsgIdRef.current
                  const showActiveSteps = isCurrentUser && isLoading && statusSteps.length > 0

                  return (
                    <div key={idx}>
                      <MessageBubble
                        message={msg}
                        statusSteps={msg.role === 'assistant' ? steps : null}
                        isActiveLoading={false}
                      />

                      {showActiveSteps && (
                        <div className="mt-3">
                          <MessageBubble
                            message={{ role: 'assistant', content: '' }}
                            statusSteps={statusSteps}
                            isActiveLoading={true}
                          />
                        </div>
                      )}

                      {msg.role === 'assistant' && msg.followupQuestions?.length > 0 && (
                        <FollowUpQuestions
                          questions={msg.followupQuestions}
                          onSelect={(q) => handleSend(q)}
                        />
                      )}
                    </div>
                  )
                })}

                {isLoading && statusSteps.length === 0 && <LoadingDots />}

                <div ref={messagesEndRef} />
              </div>
            </div>

            {/* Fade overlay at bottom of messages */}
            <div
              className="pointer-events-none absolute bottom-0 left-0 right-0 h-16"
              style={{ background: 'linear-gradient(to bottom, transparent, #F6F5F8)' }}
            />
          </div>

          {/* Input pinned to bottom */}
          <div className="shrink-0 pt-2 pb-1">
            <ChatInput
              onSend={handleSend}
              onFileUpload={handleFileUpload}
              isLoading={isLoading}
              isUploading={isUploading}
              uploadedFiles={uploadedFiles}
              onRemoveFile={handleRemoveFile}
            />
          </div>
        </>
      )}

      {/* Footer */}
      <p className="shrink-0 text-center text-[11px] text-gray-400 py-2.5">
        Decipher Terms and the Decipher Privacy Policy apply. Decipher can make mistakes, so double-check it.
      </p>
    </div>
  )
}
