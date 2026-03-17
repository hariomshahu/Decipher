import { useState, useRef, useEffect } from 'react'
import { useAuth } from '../../context/AuthContext'

function DecipherLogo({ size = 20 }) {
  return (
    <img src="/Decipher_fav_icon.svg" alt="DECipher" width={size} height={size} />
  )
}

function IconButton({ children, onClick, title, className = '' }) {
  return (
    <button
      onClick={onClick}
      title={title}
      className={`p-2 rounded-lg text-gray-500 hover:text-gray-700 hover:bg-gray-100 transition-colors ${className}`}
    >
      {children}
    </button>
  )
}

function formatRelativeDate(dateStr) {
  if (!dateStr) return ''
  const date = new Date(dateStr)
  const now = new Date()
  const diffMs = now - date
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMs / 3600000)
  const diffDays = Math.floor(diffMs / 86400000)

  if (diffMins < 1) return 'Just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays === 1) return 'Yesterday'
  if (diffDays < 7) return `${diffDays}d ago`
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

function getDateGroup(dateStr) {
  if (!dateStr) return 'Older'
  const date = new Date(dateStr)
  const now = new Date()
  const diffMs = now - date
  const diffDays = Math.floor(diffMs / 86400000)

  if (diffDays === 0) return 'Today'
  if (diffDays === 1) return 'Yesterday'
  if (diffDays < 7) return 'This Week'
  if (diffDays < 30) return 'This Month'
  return 'Older'
}

function groupConversations(conversations) {
  const groups = {}
  const order = ['Today', 'Yesterday', 'This Week', 'This Month', 'Older']

  for (const convo of conversations) {
    const group = getDateGroup(convo.updatedAt)
    if (!groups[group]) groups[group] = []
    groups[group].push(convo)
  }

  return order.filter(g => groups[g]?.length).map(g => ({ label: g, items: groups[g] }))
}

function ConversationItem({ convo, isActive, onSelect, onRename, onDelete }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const menuRef = useRef(null)

  useEffect(() => {
    if (!menuOpen) return
    const handler = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false)
    }
    document.addEventListener('mousedown', handler)
    return () => document.removeEventListener('mousedown', handler)
  }, [menuOpen])

  return (
    <div className="group relative">
      <button
        onClick={() => onSelect(convo.id)}
        className={`w-full text-left px-3 py-2.5 rounded-lg text-sm transition-colors truncate flex items-center justify-between ${
          isActive
            ? 'bg-gray-100 text-gray-900 font-medium'
            : 'text-gray-600 hover:bg-gray-50 hover:text-gray-900'
        }`}
        title={convo.title}
      >
        <span className="truncate flex-1">{convo.title}</span>

        <span
          onClick={(e) => { e.stopPropagation(); setMenuOpen(!menuOpen) }}
          className={`shrink-0 p-0.5 rounded text-gray-400 hover:text-gray-600 hover:bg-gray-200 transition-all ${
            menuOpen ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'
          }`}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="12" cy="5" r="1.5"/>
            <circle cx="12" cy="12" r="1.5"/>
            <circle cx="12" cy="19" r="1.5"/>
          </svg>
        </span>
      </button>

      {menuOpen && (
        <div
          ref={menuRef}
          className="absolute right-0 top-full mt-1 w-40 bg-white rounded-lg shadow-lg border border-gray-100 py-1 z-50 animate-fade-in"
        >
          <button
            onClick={() => { setMenuOpen(false); onRename(convo) }}
            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-gray-700 hover:bg-gray-50"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 20h9"/>
              <path d="M16.5 3.5a2.121 2.121 0 013 3L7 19l-4 1 1-4L16.5 3.5z"/>
            </svg>
            Rename
          </button>
          <button
            onClick={() => { setMenuOpen(false); onDelete(convo) }}
            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-red-600 hover:bg-red-50"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="3 6 5 6 21 6"/>
              <path d="M19 6v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6m3 0V4a2 2 0 012-2h4a2 2 0 012 2v2"/>
            </svg>
            Delete
          </button>
        </div>
      )}
    </div>
  )
}

function SkeletonList() {
  return (
    <div className="space-y-2 px-2">
      {[...Array(5)].map((_, i) => (
        <div key={i} className="h-10 bg-gray-100 rounded-lg animate-pulse" />
      ))}
    </div>
  )
}

export default function Sidebar({
  open,
  onToggle,
  conversations,
  conversationsLoading,
  activeId,
  onSelectConversation,
  onNewChat,
  onOpenLogin,
  searchQuery,
  onSearchChange,
  onRenameConversation,
  onDeleteConversation,
}) {
  const [searchOpen, setSearchOpen] = useState(false)
  const searchInputRef = useRef(null)
  const { user, isAuthenticated, signOut, loading } = useAuth()

  useEffect(() => {
    if (searchOpen && searchInputRef.current) {
      searchInputRef.current.focus()
    }
  }, [searchOpen])

  const handleToggleSearch = () => {
    if (searchOpen) {
      setSearchOpen(false)
      onSearchChange('')
    } else {
      setSearchOpen(true)
    }
  }

  const handleRename = (convo) => {
    const newTitle = prompt('Rename conversation:', convo.title)
    if (newTitle?.trim()) {
      onRenameConversation?.(convo.id, newTitle.trim())
    }
  }

  const handleDelete = (convo) => {
    if (confirm('Delete this conversation?')) {
      onDeleteConversation?.(convo.id)
    }
  }

  const grouped = groupConversations(conversations)

  return (
    <>
      {/* Collapsed rail */}
      {!open && (
        <div className="flex flex-col items-center py-4 px-1.5 border-r border-gray-100 bg-white w-[52px] shrink-0">
          <IconButton onClick={onToggle} title="Open sidebar">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <rect x="3" y="3" width="18" height="18" rx="2"/>
              <line x1="9" y1="3" x2="9" y2="21"/>
            </svg>
          </IconButton>

          <div className="mt-3">
            <IconButton onClick={onNewChat} title="New chat">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 20h9"/>
                <path d="M16.5 3.5a2.121 2.121 0 013 3L7 19l-4 1 1-4L16.5 3.5z"/>
              </svg>
            </IconButton>
          </div>
        </div>
      )}

      {/* Expanded sidebar */}
      {open && (
        <div className="w-[260px] shrink-0 border-r border-gray-100 bg-white flex flex-col h-full animate-slide-in">
          {/* Top section */}
          <div className="p-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <IconButton onClick={onToggle} title="Close sidebar">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="3" y="3" width="18" height="18" rx="2"/>
                  <line x1="9" y1="3" x2="9" y2="21"/>
                </svg>
              </IconButton>
              <IconButton onClick={handleToggleSearch} title="Search chats" className={searchOpen ? 'bg-gray-100 text-gray-700' : ''}>
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="11" cy="11" r="8"/>
                  <line x1="21" y1="21" x2="16.65" y2="16.65"/>
                </svg>
              </IconButton>
            </div>
            <IconButton onClick={onNewChat} title="New chat">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 20h9"/>
                <path d="M16.5 3.5a2.121 2.121 0 013 3L7 19l-4 1 1-4L16.5 3.5z"/>
              </svg>
            </IconButton>
          </div>

          {/* Search bar */}
          {searchOpen && (
            <div className="px-3 mb-2 animate-fade-in">
              <div className="relative">
                <svg className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-400" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <circle cx="11" cy="11" r="8"/>
                  <line x1="21" y1="21" x2="16.65" y2="16.65"/>
                </svg>
                <input
                  ref={searchInputRef}
                  type="text"
                  value={searchQuery}
                  onChange={(e) => onSearchChange(e.target.value)}
                  placeholder="Search conversations..."
                  className="w-full pl-8 pr-8 py-2 text-sm bg-gray-50 border border-gray-200 rounded-lg focus:outline-none focus:ring-1 focus:ring-brand-green focus:border-brand-green placeholder-gray-400"
                />
                {searchQuery && (
                  <button
                    onClick={() => onSearchChange('')}
                    className="absolute right-2 top-1/2 -translate-y-1/2 p-0.5 text-gray-400 hover:text-gray-600 rounded"
                  >
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                      <line x1="18" y1="6" x2="6" y2="18"/>
                      <line x1="6" y1="6" x2="18" y2="18"/>
                    </svg>
                  </button>
                )}
              </div>
            </div>
          )}

          {/* New Chat button */}
          <div className="px-3 mb-2">
            <button
              onClick={onNewChat}
              className="w-full flex items-center gap-2.5 px-3 py-2.5 text-sm font-medium text-gray-700 hover:bg-gray-50 rounded-lg transition-colors"
            >
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 20h9"/>
                <path d="M16.5 3.5a2.121 2.121 0 013 3L7 19l-4 1 1-4L16.5 3.5z"/>
              </svg>
              New chat
            </button>
          </div>

          {/* Chat history */}
          <div className="flex-1 overflow-y-auto scrollbar-thin px-2">
            {conversationsLoading && conversations.length === 0 ? (
              <SkeletonList />
            ) : conversations.length === 0 ? (
              <div className="px-3 py-8 text-center">
                {searchQuery ? (
                  <>
                    <p className="text-sm text-gray-500">No conversations found</p>
                    <p className="text-xs text-gray-400 mt-1">Try a different search term</p>
                  </>
                ) : isAuthenticated ? (
                  <>
                    <p className="text-sm text-gray-500">No conversations yet</p>
                    <p className="text-xs text-gray-400 mt-1">Start a new chat to begin</p>
                  </>
                ) : (
                  <>
                    <p className="text-sm text-gray-500">Sign in to save chats</p>
                    <p className="text-xs text-gray-400 mt-1">Your conversation history will appear here</p>
                  </>
                )}
              </div>
            ) : (
              <div className="space-y-3">
                {grouped.map(group => (
                  <div key={group.label}>
                    <div className="px-2 py-1.5">
                      <p className="text-xs font-medium text-gray-400 uppercase tracking-wider">{group.label}</p>
                    </div>
                    <div className="space-y-0.5">
                      {group.items.map(convo => (
                        <ConversationItem
                          key={convo.id}
                          convo={convo}
                          isActive={activeId === convo.id}
                          onSelect={onSelectConversation}
                          onRename={handleRename}
                          onDelete={handleDelete}
                        />
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Bottom section */}
          <div className="border-t border-gray-100 p-3 space-y-1">
            <button className="w-full flex items-center gap-2.5 px-3 py-2 text-sm text-gray-600 hover:bg-gray-50 rounded-lg transition-colors">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="3"/>
                <path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 010 2.83 2 2 0 01-2.83 0l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-2 2 2 2 0 01-2-2v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83 0 2 2 0 010-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 01-2-2 2 2 0 012-2h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 010-2.83 2 2 0 012.83 0l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 012-2 2 2 0 012 2v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 0 2 2 0 010 2.83l-.06.06A1.65 1.65 0 0019.4 9a1.65 1.65 0 001.51 1H21a2 2 0 012 2 2 2 0 01-2 2h-.09a1.65 1.65 0 00-1.51 1z"/>
              </svg>
              Settings
            </button>

            {loading ? (
              <div className="flex items-center justify-center py-3">
                <div className="w-5 h-5 border-2 border-gray-200 border-t-brand-green rounded-full animate-spin" />
              </div>
            ) : isAuthenticated && user ? (
              <div className="flex items-center gap-2.5 px-3 py-2 group">
                <div className="w-8 h-8 rounded-full bg-brand-green/10 flex items-center justify-center text-xs font-semibold text-brand-green shrink-0">
                  {(user.name || user.email || '?').split(' ').map(w => w[0]).join('').toUpperCase().slice(0, 2)}
                </div>
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium text-gray-900 truncate">{user.name}</p>
                  <p className="text-xs text-gray-400 truncate">{user.email}</p>
                </div>
                <button
                  onClick={() => signOut()}
                  title="Sign out"
                  className="p-1 rounded text-gray-400 hover:text-red-500 hover:bg-red-50 opacity-0 group-hover:opacity-100 transition-all"
                >
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4"/>
                    <polyline points="16 17 21 12 16 7"/>
                    <line x1="21" y1="12" x2="9" y2="12"/>
                  </svg>
                </button>
              </div>
            ) : (
              <button
                onClick={onOpenLogin}
                className="w-full flex items-center justify-center gap-2 px-3 py-2.5 text-sm font-medium text-white rounded-lg transition-colors hover:opacity-90"
                style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M15 3h4a2 2 0 012 2v14a2 2 0 01-2 2h-4"/>
                  <polyline points="10 17 15 12 10 7"/>
                  <line x1="15" y1="12" x2="3" y2="12"/>
                </svg>
                Sign in
              </button>
            )}
          </div>
        </div>
      )}
    </>
  )
}
