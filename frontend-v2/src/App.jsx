import { AuthProvider } from './context/AuthContext'
import AuthGate from './components/auth/AuthGate'
import ChatLayout from './components/chat/ChatLayout'

function App() {
  return (
    <AuthProvider>
      <AuthGate>
        <ChatLayout />
      </AuthGate>
    </AuthProvider>
  )
}

export default App
