import { useState } from 'react'
import { useAuth } from '../../context/AuthContext'

function DecipherLogo({ size = 20 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
      <circle cx="16" cy="16" r="14" stroke="#00A17D" strokeWidth="2" fill="#00A17D" fillOpacity="0.08"/>
      <path d="M11 11.5C11 10.672 11.672 10 12.5 10H15C18.314 10 21 12.686 21 16C21 19.314 18.314 22 15 22H12.5C11.672 22 11 21.328 11 20.5V11.5Z" stroke="#00A17D" strokeWidth="1.8" fill="none"/>
      <circle cx="16" cy="16" r="2.5" fill="#00A17D"/>
    </svg>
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

export default function Sidebar({ open, onToggle, conversations, activeId, onSelectConversation, onNewChat, onOpenLogin }) {
  const [searchQuery, setSearchQuery] = useState('')
  const { user, isAuthenticated, signOut, loading } = useAuth()

  const filteredConversations = conversations.filter(c =>
    c.title.toLowerCase().includes(searchQuery.toLowerCase())
  )

  return (
    <>
      {/* Collapsed rail - always visible when sidebar is closed */}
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
              <IconButton title="Search">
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
            <div className="px-2 py-2">
              <p className="text-xs font-medium text-gray-400 uppercase tracking-wider">Your Chats</p>
            </div>
            <div className="space-y-0.5">
              {filteredConversations.map(convo => (
                <button
                  key={convo.id}
                  onClick={() => onSelectConversation(convo.id)}
                  className={`w-full text-left px-3 py-2.5 rounded-lg text-sm transition-colors group truncate ${
                    activeId === convo.id
                      ? 'bg-gray-100 text-gray-900 font-medium'
                      : 'text-gray-600 hover:bg-gray-50 hover:text-gray-900'
                  }`}
                  title={convo.title}
                >
                  <span className="truncate block">{convo.title}</span>
                </button>
              ))}
            </div>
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
