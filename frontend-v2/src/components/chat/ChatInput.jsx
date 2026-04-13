import { useState, useRef, useEffect } from 'react'

export default function ChatInput({ onSend, onFileUpload, isLoading, isUploading, uploadedFiles, onRemoveFile, extendedThinking, onToggleExtendedThinking }) {
  const [input, setInput] = useState('')
  const [showDocInfo, setShowDocInfo] = useState(false)
  const textareaRef = useRef(null)
  const fileInputRef = useRef(null)
  const infoRef = useRef(null)

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (infoRef.current && !infoRef.current.contains(e.target)) {
        setShowDocInfo(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  useEffect(() => {
    if (!textareaRef.current) return
    const el = textareaRef.current
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }, [input])

  const handleSubmit = (e) => {
    e?.preventDefault()
    const text = input.trim()
    if (!text || isLoading) return
    onSend(text)
    setInput('')
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
    }
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSubmit()
    }
  }

  const handleFileChange = async (e) => {
    const files = Array.from(e.target.files || [])
    for (const file of files) {
      await onFileUpload(file)
    }
    if (fileInputRef.current) {
      fileInputRef.current.value = ''
    }
  }

  return (
    <div className="w-full max-w-[720px] mx-auto px-4 pb-3">
      {/* Uploaded files pills */}
      {uploadedFiles.length > 0 && (
        <div className="flex flex-wrap gap-2 mb-2 px-1">
          {uploadedFiles.map((file, idx) => (
            <div key={file.id || idx} className="flex items-center gap-1.5 bg-gray-50 border border-gray-200 rounded-lg px-2.5 py-1.5 text-xs text-gray-600">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
                <polyline points="14 2 14 8 20 8"/>
              </svg>
              <span className="max-w-[140px] truncate">{file.filename}</span>
              {file.num_pages && <span className="text-gray-400">({file.num_pages}p)</span>}
              <button
                onClick={() => onRemoveFile(idx)}
                className="ml-0.5 text-gray-400 hover:text-gray-600 transition-colors"
              >
                <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <line x1="18" y1="6" x2="6" y2="18"/>
                  <line x1="6" y1="6" x2="18" y2="18"/>
                </svg>
              </button>
            </div>
          ))}
        </div>
      )}

      <form onSubmit={handleSubmit} className="relative">
        <div className="relative border border-gray-200 rounded-2xl bg-white shadow-sm focus-within:border-gray-300 focus-within:shadow-md transition-all">
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Type or share a document..."
            rows={1}
            disabled={isLoading}
            className="w-full resize-none bg-transparent px-4 pt-3.5 pb-12 text-sm text-gray-900 placeholder-gray-400 focus:outline-none min-h-[52px] max-h-[200px]"
          />

          {/* Bottom bar inside input */}
          <div className="absolute bottom-0 left-0 right-0 flex items-center justify-between px-3 pb-2.5">
            <div className="flex items-center gap-1">
              {/* Document info */}
              <div className="relative" ref={infoRef}>
                <button
                  type="button"
                  onClick={() => setShowDocInfo((v) => !v)}
                  className="p-1.5 rounded-lg text-gray-400 hover:text-gray-500 hover:bg-gray-50 transition-colors"
                  title="Uploaded documents info"
                >
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="10"/>
                    <line x1="12" y1="16" x2="12" y2="12"/>
                    <line x1="12" y1="8" x2="12.01" y2="8"/>
                  </svg>
                </button>

                {showDocInfo && (
                  <div className="absolute bottom-full left-0 mb-2 w-64 bg-white border border-gray-200 rounded-xl shadow-lg p-3 z-50">
                    <p className="text-xs font-medium text-gray-700 mb-2">Uploaded Documents</p>
                    {uploadedFiles.length === 0 ? (
                      <p className="text-xs text-gray-400">No documents uploaded yet. Use the attachment button to upload PDF, DOCX, or TXT files.</p>
                    ) : (
                      <ul className="space-y-1.5">
                        {uploadedFiles.map((file, idx) => (
                          <li key={file.id || idx} className="flex items-center gap-2 text-xs text-gray-600">
                            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="shrink-0">
                              <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/>
                              <polyline points="14 2 14 8 20 8"/>
                            </svg>
                            <span className="truncate">{file.filename}</span>
                            {file.num_pages && <span className="text-gray-400 shrink-0">({file.num_pages}p)</span>}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
              </div>

              {/* Attachment */}
              <input
                type="file"
                ref={fileInputRef}
                onChange={handleFileChange}
                accept=".pdf,.docx,.txt"
                multiple
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={isUploading}
                className="flex items-center gap-1 px-2 py-1.5 rounded-lg text-gray-400 hover:text-gray-500 hover:bg-gray-50 transition-colors text-xs disabled:opacity-50"
                title="Attach file"
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>
                </svg>
                {isUploading ? (
                  <span className="text-gray-400">Uploading...</span>
                ) : (
                  <span>Attachment</span>
                )}
              </button>
            </div>

            <div className="flex items-center gap-1.5">
              {/* Extended thinking toggle */}
              <button
                type="button"
                onClick={onToggleExtendedThinking}
                className={`flex items-center gap-1 px-2 py-1 rounded-lg text-xs transition-all ${
                  extendedThinking
                    ? 'bg-orange-50 text-orange-600 border border-orange-200'
                    : 'text-gray-400 hover:text-gray-500 hover:bg-gray-50'
                }`}
                title={extendedThinking ? 'Extended thinking ON — deep document analysis enabled' : 'Extended thinking OFF — quick responses'}
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M12 2a7 7 0 017 7c0 2.38-1.19 4.47-3 5.74V17a2 2 0 01-2 2h-4a2 2 0 01-2-2v-2.26C6.19 13.47 5 11.38 5 9a7 7 0 017-7z" />
                  <line x1="9" y1="21" x2="15" y2="21" />
                </svg>
                <span className="hidden sm:inline">{extendedThinking ? 'Deep' : 'Quick'}</span>
              </button>

            {/* Send button */}
            <button
              type="submit"
              disabled={isLoading || !input.trim()}
              className={`p-2 rounded-full transition-all ${
                input.trim() && !isLoading
                  ? 'bg-gray-800 text-white hover:bg-gray-700'
                  : 'bg-gray-100 text-gray-300 cursor-not-allowed'
              }`}
              title="Send message"
            >
              {isLoading ? (
                <svg className="animate-spin w-4 h-4" viewBox="0 0 24 24" fill="none">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"/>
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"/>
                </svg>
              ) : (
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <line x1="12" y1="19" x2="12" y2="5"/>
                  <polyline points="5 12 12 5 19 12"/>
                </svg>
              )}
            </button>
            </div>
          </div>
        </div>
      </form>

    </div>
  )
}
