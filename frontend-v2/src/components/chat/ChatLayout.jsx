import { useState, useCallback, useEffect, useRef } from 'react'
import Sidebar from './Sidebar'
import ChatView from './ChatView'
import LoginModal from '../auth/LoginModal'
import StatisticsPage from '../features/StatisticsPage'
import DecfinderPage from '../features/DecfinderPage'
import MelAgentPage from '../features/MelAgentPage'
import FarAgentPage from '../features/FarAgentPage'
import AnalysisPage from '../features/AnalysisPage'
import EvidencePage from '../features/EvidencePage'
import { useAuth } from '../../context/AuthContext'
import {
  getConversations,
  getConversation,
  updateConversation,
  deleteConversation as deleteConversationApi,
} from '../../services/api'

const FEATURE_PAGES = {
  'statistics': StatisticsPage,
  'decfinder': DecfinderPage,
  'mel-agent': MelAgentPage,
  'far-agent': FarAgentPage,
  'analysis': AnalysisPage,
  'evidence': EvidencePage,
}

export default function ChatLayout() {
  const { isAuthenticated } = useAuth()

  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [conversations, setConversations] = useState([])
  const [conversationsLoading, setConversationsLoading] = useState(false)
  const [activeConversationId, setActiveConversationId] = useState(null)
  const [initialMessages, setInitialMessages] = useState(null)
  const [conversationLoading, setConversationLoading] = useState(false)
  const [chatKey, setChatKey] = useState(0)
  const [chatTitle, setChatTitle] = useState(null)
  const [loginOpen, setLoginOpen] = useState(false)
  const [activeFeature, setActiveFeature] = useState('chat')
  const [searchQuery, setSearchQuery] = useState('')

  const searchTimeoutRef = useRef(null)

  // Fetch conversations from backend
  const fetchConversations = useCallback(async (query = '') => {
    if (!isAuthenticated) {
      setConversations([])
      return
    }
    setConversationsLoading(true)
    try {
      const data = await getConversations(query)
      if (data.success) {
        setConversations(data.conversations.map(c => ({
          id: c.id,
          title: c.title,
          updatedAt: c.updated_at,
          createdAt: c.created_at,
          messageCount: c.message_count,
        })))
      }
    } catch (err) {
      console.error('Failed to load conversations:', err)
    } finally {
      setConversationsLoading(false)
    }
  }, [isAuthenticated])

  useEffect(() => {
    fetchConversations()
  }, [fetchConversations])

  // Debounced search
  useEffect(() => {
    if (searchTimeoutRef.current) clearTimeout(searchTimeoutRef.current)
    searchTimeoutRef.current = setTimeout(() => {
      fetchConversations(searchQuery)
    }, 300)
    return () => clearTimeout(searchTimeoutRef.current)
  }, [searchQuery, fetchConversations])

  const handleNewChat = useCallback(() => {
    setActiveConversationId(null)
    setInitialMessages(null)
    setChatTitle(null)
    setChatKey(k => k + 1)
    setActiveFeature('chat')
  }, [])

  const handleSelectConversation = useCallback(async (id) => {
    if (id === activeConversationId) return

    setActiveConversationId(id)
    setActiveFeature('chat')
    setConversationLoading(true)

    const convo = conversations.find(c => c.id === id)
    setChatTitle(convo?.title || null)

    try {
      const data = await getConversation(id)
      if (data.success) {
        setChatTitle(data.conversation.title)
        setInitialMessages(data.conversation.messages || [])
        setChatKey(k => k + 1)
      }
    } catch (err) {
      console.error('Failed to load conversation:', err)
    } finally {
      setConversationLoading(false)
    }
  }, [conversations, activeConversationId])

  const handleTitleUpdate = useCallback((title) => {
    setChatTitle(title)
  }, [])

  const handleRenameConversation = useCallback(async (id, newTitle) => {
    // Optimistic update
    setConversations(prev => prev.map(c => c.id === id ? { ...c, title: newTitle } : c))
    if (activeConversationId === id) setChatTitle(newTitle)

    try {
      await updateConversation(id, { title: newTitle })
    } catch (err) {
      console.error('Failed to rename:', err)
      fetchConversations(searchQuery)
    }
  }, [activeConversationId, fetchConversations, searchQuery])

  const handleDeleteConversation = useCallback(async (id) => {
    // Optimistic update
    setConversations(prev => prev.filter(c => c.id !== id))

    if (activeConversationId === id) {
      setActiveConversationId(null)
      setInitialMessages(null)
      setChatTitle(null)
      setChatKey(k => k + 1)
    }

    try {
      await deleteConversationApi(id)
    } catch (err) {
      console.error('Failed to delete:', err)
      fetchConversations(searchQuery)
    }
  }, [activeConversationId, fetchConversations, searchQuery])

  // When a new conversation is created during streaming
  const handleConversationCreated = useCallback((convId, title) => {
    setActiveConversationId(convId)
    setConversations(prev => [
      { id: convId, title, updatedAt: new Date().toISOString(), createdAt: new Date().toISOString(), messageCount: 0 },
      ...prev,
    ])
  }, [])

  const FeaturePage = FEATURE_PAGES[activeFeature]

  return (
    <div className="flex h-screen overflow-hidden bg-[#F6F5F8]">
      {activeFeature === 'chat' && (
        <Sidebar
          open={sidebarOpen}
          onToggle={() => setSidebarOpen(!sidebarOpen)}
          conversations={conversations}
          conversationsLoading={conversationsLoading}
          activeId={activeConversationId}
          onSelectConversation={handleSelectConversation}
          onNewChat={handleNewChat}
          onOpenLogin={() => setLoginOpen(true)}
          searchQuery={searchQuery}
          onSearchChange={setSearchQuery}
          onRenameConversation={handleRenameConversation}
          onDeleteConversation={handleDeleteConversation}
        />
      )}

      <div className="flex-1 flex flex-col min-w-0">
        {activeFeature === 'chat' ? (
          <ChatView
            key={chatKey}
            conversationId={activeConversationId}
            initialMessages={initialMessages}
            conversationLoading={conversationLoading}
            title={chatTitle}
            onTitleUpdate={handleTitleUpdate}
            sidebarOpen={sidebarOpen}
            onToggleSidebar={() => setSidebarOpen(!sidebarOpen)}
            activeFeature={activeFeature}
            onSelectFeature={setActiveFeature}
            onConversationCreated={handleConversationCreated}
            onRenameConversation={handleRenameConversation}
            onDeleteConversation={handleDeleteConversation}
          />
        ) : (
          <FeaturePageWrapper
            activeFeature={activeFeature}
            onSelectFeature={setActiveFeature}
          >
            <FeaturePage />
          </FeaturePageWrapper>
        )}
      </div>

      <LoginModal open={loginOpen} onClose={() => setLoginOpen(false)} />
    </div>
  )
}

function FeaturePageWrapper({ children, activeFeature, onSelectFeature }) {
  return (
    <div className="flex flex-col h-full">
      <AppHeader activeFeature={activeFeature} onSelectFeature={onSelectFeature} />
      <div className="flex-1 overflow-y-auto scrollbar-thin">
        {children}
      </div>
    </div>
  )
}

import FeatureDropdown from '../shared/FeatureDropdown'

function DecipherLogo({ size = 24 }) {
  return (
    <img src="/Decipher_fav_icon.svg" alt="DECipher" width={size} height={size} />
  )
}

function AppHeader({ activeFeature, onSelectFeature }) {
  return (
    <header className="flex items-center justify-between px-4 h-14 border-b border-gray-100 shrink-0 bg-white">
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2">
          <DecipherLogo size={24} />
          <span className="text-base font-semibold text-gray-900 tracking-tight">DECipher</span>
        </div>
        <div className="h-5 w-px bg-gray-200" />
        <FeatureDropdown activeFeature={activeFeature} onSelectFeature={onSelectFeature} />
      </div>

      <button
        className="px-5 py-2 text-white text-sm font-normal rounded-lg hover:opacity-90 transition-opacity"
        style={{ background: 'linear-gradient(135deg, #0A646E 0%, #161C24 40%, #161C24 60%, #47135E 100%)' }}
      >
        Upgrade to Plus
      </button>
    </header>
  )
}

export { AppHeader }
