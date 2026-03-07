import { AuthProvider } from './context/AuthContext'
import ChatLayout from './components/chat/ChatLayout'

function App() {
  return (
    <AuthProvider>
      <ChatLayout />
    </AuthProvider>
  )
}

export default App
