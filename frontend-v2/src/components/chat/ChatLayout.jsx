import { useState, useCallback } from 'react'
import Sidebar from './Sidebar'
import ChatView from './ChatView'
import LoginModal from '../auth/LoginModal'
import StatisticsPage from '../features/StatisticsPage'
import DecfinderPage from '../features/DecfinderPage'
import MelAgentPage from '../features/MelAgentPage'
import FarAgentPage from '../features/FarAgentPage'
import AnalysisPage from '../features/AnalysisPage'
import EvidencePage from '../features/EvidencePage'

const MOCK_HISTORY = [
  { id: '1', title: 'USAID Governance Reforms Sustainability', updatedAt: new Date() },
  { id: '2', title: 'Sustainability of USAID-Supported Reforms', updatedAt: new Date() },
  { id: '3', title: 'Long-Term Impact of USAID Programs', updatedAt: new Date() },
  { id: '4', title: 'Post-Project Sustainability', updatedAt: new Date() },
  { id: '5', title: 'Assessing the Durability of Reforms', updatedAt: new Date() },
  { id: '6', title: 'Institutional Sustainability Metrics', updatedAt: new Date() },
  { id: '7', title: 'Enduring Effects of USAID Governance', updatedAt: new Date() },
  { id: '8', title: 'Governance Reform Outcomes Analysis', updatedAt: new Date() },
  { id: '9', title: 'From Implementation to Long-term Impact', updatedAt: new Date() },
  { id: '10', title: 'Measuring Sustainability in USAID Projects', updatedAt: new Date() },
  { id: '11', title: 'What Lasts? Sustainability of Aid Programs', updatedAt: new Date() },
  { id: '12', title: 'USAID Governance Reforms: A Review', updatedAt: new Date() },
  { id: '13', title: 'Sustaining Democratic Governance Reforms', updatedAt: new Date() },
]

const FEATURE_PAGES = {
  'statistics': StatisticsPage,
  'decfinder': DecfinderPage,
  'mel-agent': MelAgentPage,
  'far-agent': FarAgentPage,
  'analysis': AnalysisPage,
  'evidence': EvidencePage,
}

export default function ChatLayout() {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [conversations, setConversations] = useState(MOCK_HISTORY)
  const [activeConversationId, setActiveConversationId] = useState(null)
  const [chatKey, setChatKey] = useState(0)
  const [chatTitle, setChatTitle] = useState(null)
  const [loginOpen, setLoginOpen] = useState(false)
  const [activeFeature, setActiveFeature] = useState('chat')

  const handleNewChat = useCallback(() => {
    setActiveConversationId(null)
    setChatTitle(null)
    setChatKey(k => k + 1)
    setActiveFeature('chat')
  }, [])

  const handleSelectConversation = useCallback((id) => {
    const convo = conversations.find(c => c.id === id)
    setActiveConversationId(id)
    setChatTitle(convo?.title || null)
    setActiveFeature('chat')
  }, [conversations])

  const handleTitleUpdate = useCallback((title) => {
    setChatTitle(title)
  }, [])

  const FeaturePage = FEATURE_PAGES[activeFeature]

  return (
    <div className="flex h-screen overflow-hidden bg-[#F6F5F8]">
      <Sidebar
        open={sidebarOpen}
        onToggle={() => setSidebarOpen(!sidebarOpen)}
        conversations={conversations}
        activeId={activeConversationId}
        onSelectConversation={handleSelectConversation}
        onNewChat={handleNewChat}
        onOpenLogin={() => setLoginOpen(true)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        {activeFeature === 'chat' ? (
          <ChatView
            key={chatKey}
            conversationId={activeConversationId}
            title={chatTitle}
            onTitleUpdate={handleTitleUpdate}
            sidebarOpen={sidebarOpen}
            onToggleSidebar={() => setSidebarOpen(!sidebarOpen)}
            activeFeature={activeFeature}
            onSelectFeature={setActiveFeature}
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
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg">
      <circle cx="16" cy="16" r="14" stroke="#00A17D" strokeWidth="2" fill="#00A17D" fillOpacity="0.08"/>
      <path d="M11 11.5C11 10.672 11.672 10 12.5 10H15C18.314 10 21 12.686 21 16C21 19.314 18.314 22 15 22H12.5C11.672 22 11 21.328 11 20.5V11.5Z" stroke="#00A17D" strokeWidth="1.8" fill="none"/>
      <circle cx="16" cy="16" r="2.5" fill="#00A17D"/>
    </svg>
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
