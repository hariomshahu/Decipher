import { useState, useRef, useEffect } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { uploadFile, streamChatMessage } from '../services/api';
import jsPDF from 'jspdf';

// Custom components for react-markdown with minimal spacing
const markdownComponents = {
  // Headers - minimal spacing
  h1: ({ children }) => (
    <h1 className="text-2xl font-bold text-[#00A17D] mt-1 mb-1">{children}</h1>
  ),
  h2: ({ children }) => (
    <h2 className="text-xl font-bold text-[#00A17D] mt-1 mb-1 pb-1 border-b border-[#00A17D]/30">{children}</h2>
  ),
  h3: ({ children }) => (
    <h3 className="text-lg font-bold text-[#00A17D] mt-1 mb-1 pb-1 border-b border-[#00A17D]/20">{children}</h3>
  ),
  
  // Paragraphs - minimal spacing
  p: ({ children }) => (
    <p className="mb-1 text-[#3B3838] leading-relaxed">{children}</p>
  ),
  
  // Lists - no indentation, minimal spacing
  ul: ({ children }) => (
    <ul className="list-disc list-inside space-y-0 my-0 ml-0">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="list-decimal list-outside space-y-0 my-0 ml-5">{children}</ol>
  ),
  li: ({ children }) => (
    <li className="mb-0 text-[#3B3838]">{children}</li>
  ),
  
  // Code blocks - minimal spacing
  pre: ({ children }) => (
    <pre className="bg-[#3B3838]/10 border border-[#00A17D]/20 rounded-lg p-2 my-1 overflow-x-auto">{children}</pre>
  ),
  code: ({ inline, children }) => {
    if (inline) {
      return (
        <code className="bg-[#00A17D]/10 text-[#00A17D] px-1.5 py-0.5 rounded text-sm font-mono">
          {children}
        </code>
      );
    }
    return (
      <code className="text-sm text-[#3B3838] font-mono">{children}</code>
    );
  },
  
  // Horizontal rules - minimal spacing
  hr: () => <hr className="my-1 border-[#00A17D]/20" />,
  
  // Links
  a: ({ href, children }) => (
    <a 
      href={href} 
      target="_blank" 
      rel="noopener noreferrer" 
      className="text-[#00A17D] hover:text-[#00A17D]/80 underline"
    >
      {children}
    </a>
  ),
  
  // Bold and italic
  strong: ({ children }) => (
    <strong className="font-semibold text-[#3B3838]">{children}</strong>
  ),
  em: ({ children }) => (
    <em className="italic text-[#3B3838]">{children}</em>
  ),
  
  // Tables - proper styling for markdown tables
  table: ({ children }) => (
    <div className="overflow-x-auto my-4">
      <table className="min-w-full border-collapse border border-[#00A17D]/30 rounded-lg">
        {children}
      </table>
    </div>
  ),
  thead: ({ children }) => (
    <thead className="bg-[#00A17D]/10">{children}</thead>
  ),
  tbody: ({ children }) => (
    <tbody className="bg-white divide-y divide-[#00A17D]/20">{children}</tbody>
  ),
  tr: ({ children }) => (
    <tr className="hover:bg-[#00A17D]/5 transition-colors">{children}</tr>
  ),
  th: ({ children }) => (
    <th className="px-4 py-3 text-left text-sm font-semibold text-[#00A17D] border-b border-[#00A17D]/30">
      {children}
    </th>
  ),
  td: ({ children }) => (
    <td className="px-4 py-3 text-sm text-[#3B3838] border-b border-[#00A17D]/10">
      {children}
    </td>
  ),
};

function Chat() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [streamingStatus, setStreamingStatus] = useState('');
  const [statusSteps, setStatusSteps] = useState([]); // Perplexity-style connected steps
  const [statusStepsByMessage, setStatusStepsByMessage] = useState({}); // Store steps per message
  const [expandedStatusMessages, setExpandedStatusMessages] = useState(new Set()); // Track expanded status sections
  const [uploadedFiles, setUploadedFiles] = useState([]);
  const [isUploading, setIsUploading] = useState(false);
  const [showUploadInfo, setShowUploadInfo] = useState(false);
  
  // Document limit constants (based on Nova Pro 300K tokens, ~240K available for uploads)
  const MAX_PAGES = 960; // ~240K tokens / ~250 tokens per page
  const WARNING_PAGES = 768; // 80% of max (warning threshold)
  const messagesEndRef = useRef(null);
  const fileInputRef = useRef(null);
  const currentMessageIdRef = useRef(null);
  const uploadInfoRef = useRef(null);
  const textareaRef = useRef(null);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  useEffect(() => {
    if (messages.length === 0 && !streamingStatus && statusSteps.length === 0) {
      return;
    }
    scrollToBottom();
  }, [messages, streamingStatus, statusSteps]);

  // Close upload info when clicking outside
  useEffect(() => {
    const handleClickOutside = (event) => {
      if (uploadInfoRef.current && !uploadInfoRef.current.contains(event.target)) {
        setShowUploadInfo(false);
      }
    };

    if (showUploadInfo) {
      document.addEventListener('mousedown', handleClickOutside);
      return () => document.removeEventListener('mousedown', handleClickOutside);
    }
  }, [showUploadInfo]);

  useEffect(() => {
    if (!textareaRef.current) return;
    const textarea = textareaRef.current;
    textarea.style.height = 'auto';
    const maxHeight = 240;
    textarea.style.height = `${Math.min(textarea.scrollHeight, maxHeight)}px`;
  }, [input]);

  const handleFileUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;

    // Check file size (10MB limit)
    const maxSize = 10 * 1024 * 1024; // 10MB
    if (file.size > maxSize) {
      alert(`File too large. Maximum size is ${(maxSize / 1024 / 1024).toFixed(0)}MB`);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      return;
    }

    // Check file type
    const allowedExtensions = ['pdf', 'docx', 'txt'];
    const fileExtension = file.name.split('.').pop()?.toLowerCase();
    if (!fileExtension || !allowedExtensions.includes(fileExtension)) {
      alert(`File type not allowed. Allowed types: ${allowedExtensions.join(', ')}`);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      return;
    }

    // Calculate current total pages
    const currentTotalPages = uploadedFiles.reduce((sum, f) => sum + (f.num_pages || 0), 0);
    
    // Estimate pages for new file (rough estimate: ~1250 chars per page)
    // We'll get exact count from backend, but check file size as preliminary check
    const estimatedPages = Math.max(1, Math.ceil(file.size / 5000)); // Rough estimate: 5KB per page
    
    // Check if adding this file would exceed limit
    if (currentTotalPages + estimatedPages > MAX_PAGES) {
      const remainingPages = MAX_PAGES - currentTotalPages;
      if (remainingPages <= 0) {
        alert(`Document limit reached! You have already uploaded ${currentTotalPages} pages (max: ${MAX_PAGES} pages). Please remove some documents before uploading more.`);
      } else {
        alert(`This file would exceed the document limit. You have ${remainingPages} pages remaining (current: ${currentTotalPages}/${MAX_PAGES} pages).`);
      }
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      return;
    }

    setIsUploading(true);
    try {
      const result = await uploadFile(file);
      if (result.success) {
        const newFile = result.file;
        const newTotalPages = currentTotalPages + (newFile.num_pages || 0);
        
        // Final check with actual page count
        if (newTotalPages > MAX_PAGES) {
          alert(`Document limit exceeded! This file has ${newFile.num_pages} pages, which would exceed the limit of ${MAX_PAGES} pages. Please remove some documents first.`);
          if (fileInputRef.current) {
            fileInputRef.current.value = '';
          }
          setIsUploading(false);
          return;
        }
        
        setUploadedFiles([...uploadedFiles, newFile]);
        
        // Show warning if approaching limit
        if (newTotalPages >= WARNING_PAGES && newTotalPages < MAX_PAGES) {
          const remaining = MAX_PAGES - newTotalPages;
          alert(`Warning: You're approaching the document limit. ${remaining} pages remaining (${newTotalPages}/${MAX_PAGES} pages used).`);
        }
        
        // Add system message
        setMessages([...messages, {
          role: 'system',
          content: `File uploaded: ${newFile.filename} (${newFile.num_pages || '?'} pages, ${(newFile.size / 1024).toFixed(1)}KB) - Total: ${newTotalPages}/${MAX_PAGES} pages`,
          timestamp: new Date()
        }]);
      } else {
        throw new Error(result.error || 'Upload failed');
      }
    } catch (error) {
      console.error('File upload error:', error);
      const errorMessage = error.message || 'Failed to upload file. Please check the file format and try again.';
      alert(errorMessage);
    } finally {
      setIsUploading(false);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    }
  };

  const handleSubmit = async (e, questionOverride = null) => {
    try {
      if (e && typeof e.preventDefault === 'function') {
    e.preventDefault();
      }
    const questionToSubmit = questionOverride || input.trim();
    if (!questionToSubmit || isLoading) return;

    const userMessage = {
      role: 'user',
      content: questionToSubmit,
      timestamp: new Date(),
      id: Date.now().toString() // Unique ID for this message
    };

    const messageId = userMessage.id;
    currentMessageIdRef.current = messageId;

    setMessages([...messages, userMessage]);
    setInput(questionOverride ? questionOverride : '');
    setIsLoading(true);
    setStreamingStatus('');
    setStatusSteps([]); // Clear previous status steps
    setStatusStepsByMessage(prev => ({ ...prev, [messageId]: [] })); // Initialize steps for this message

      const conversationHistory = messages.map(msg => ({
        role: msg.role,
        content: msg.content
      }));

      await streamChatMessage(
        questionToSubmit,
        conversationHistory,
        uploadedFiles,
        (event) => {
          if (event.type === 'status') {
            setStreamingStatus(event.message);
            const messageId = currentMessageIdRef.current;
            if (messageId) {
              // Add to connected status steps (Perplexity-style) for current message
              setStatusSteps(prev => {
                if (prev.includes(event.message)) {
                  return prev;
                }
                return [...prev, event.message];
              });
              // Also store in message-specific steps
              setStatusStepsByMessage(prev => {
                const currentSteps = prev[messageId] || [];
                if (currentSteps.includes(event.message)) {
                  return prev;
                }
                return {
                  ...prev,
                  [messageId]: [...currentSteps, event.message]
                };
              });
            }
          } else if (event.type === 'answer') {
            // Create a new message object (don't mutate)
            const messageId = currentMessageIdRef.current;
            const assistantMessage = {
              role: 'assistant',
              content: event.content,
              sources: event.sources || [],
              timestamp: new Date(),
              relatedMessageId: messageId, // Link to the user message
              followupQuestions: [] // Initialize empty, will be populated if received
            };
            setMessages(prev => [...prev, assistantMessage]);
            setStreamingStatus('');
            setStatusSteps([]); // Clear active status steps when answer arrives
            // Keep statusStepsByMessage for collapsible display
            setIsLoading(false);  // Set loading false when answer arrives
            currentMessageIdRef.current = null;
          } else if (event.type === 'followup_questions') {
            // Add follow-up questions to the last assistant message
            setMessages(prev => {
              const updated = [...prev];
              const lastAssistantIndex = updated.length - 1;
              if (lastAssistantIndex >= 0 && updated[lastAssistantIndex].role === 'assistant') {
                updated[lastAssistantIndex] = {
                  ...updated[lastAssistantIndex],
                  followupQuestions: event.questions || []
                };
              }
              return updated;
            });
          } else if (event.type === 'error') {
            setMessages(prev => [...prev, {
              role: 'error',
              content: `Error: ${event.message}`,
              timestamp: new Date()
            }]);
            setStreamingStatus('');
            setStatusSteps([]);
            setIsLoading(false);  // Set loading false on error too
          } else if (event.type === 'done') {
            setIsLoading(false);
            setStreamingStatus('');
            // Status steps will be cleared when answer arrives
          }
        }
      );
    } catch (error) {
      console.error('Chat error:', error);
      setMessages(prev => [...prev, {
        role: 'error',
        content: `Error: ${error.message || 'An unexpected error occurred. Please try again.'}`,
        timestamp: new Date()
      }]);
      setIsLoading(false);
      setStreamingStatus('');
      setStatusSteps([]);
    }
  };

  const formatTime = (date) => {
    return date.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' });
  };

  const downloadConversationAsPDF = async (onlyLastConversation = false) => {
    if (messages.length === 0) {
      alert('No conversation to download');
      return;
    }

    // Filter messages if only last conversation is requested
    let messagesToDownload = messages;
    if (onlyLastConversation) {
      // Find the last user message and its corresponding assistant response
      let lastUserIndex = -1;
      for (let i = messages.length - 1; i >= 0; i--) {
        if (messages[i].role === 'user') {
          lastUserIndex = i;
          break;
        }
      }
      
      if (lastUserIndex !== -1) {
        // Include the last user message and all messages after it (assistant response, etc.)
        messagesToDownload = messages.slice(lastUserIndex);
      } else {
        // If no user message found, just get the last message
        messagesToDownload = messages.slice(-1);
      }
    }

    if (messagesToDownload.length === 0) {
      alert('No conversation to download');
      return;
    }

    const doc = new jsPDF();
    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();
    const margin = 20;
    const maxWidth = pageWidth - 2 * margin;
    let yPos = margin;
    const lineHeight = 7;
    const paragraphSpacing = 5;

    // Load and add logo
    try {
      const logoImg = new Image();
      logoImg.crossOrigin = 'anonymous';
      
      // Convert image to base64 data URL for jsPDF
      const logoDataUrl = await new Promise((resolve, reject) => {
        logoImg.onload = () => {
          try {
            const canvas = document.createElement('canvas');
            canvas.width = logoImg.width;
            canvas.height = logoImg.height;
            const ctx = canvas.getContext('2d');
            ctx.drawImage(logoImg, 0, 0);
            const dataUrl = canvas.toDataURL('image/png');
            resolve(dataUrl);
          } catch (err) {
            reject(err);
          }
        };
        logoImg.onerror = reject;
        logoImg.src = '/logomark full color@3x.png';
      });
      
      // Add logo to PDF (resize to fit - max height 15mm)
      const logoHeight = 15;
      const logoWidth = (logoImg.width / logoImg.height) * logoHeight;
      doc.addImage(logoDataUrl, 'PNG', margin, yPos, logoWidth, logoHeight);
      yPos += logoHeight + 10;
    } catch (error) {
      console.warn('Could not load logo for PDF:', error);
      // Continue without logo if it fails to load
    }

    // Helper function to add text with word wrapping
    const addWrappedText = (text, x, y, maxWidth, fontSize = 10, color = [0, 0, 0]) => {
      doc.setFontSize(fontSize);
      doc.setTextColor(color[0], color[1], color[2]);
      const lines = doc.splitTextToSize(text, maxWidth);
      doc.text(lines, x, y);
      return lines.length * (fontSize * 0.4) + 2;
    };

    // Helper function to check if we need a new page
    const checkNewPage = (requiredHeight) => {
      if (yPos + requiredHeight > pageHeight - margin) {
        doc.addPage();
        yPos = margin;
        return true;
      }
      return false;
    };

    // Title
    doc.setFontSize(18);
    doc.setTextColor(0, 161, 125); // #00A17D
    doc.setFont('helvetica', 'bold');
    doc.text('Conversation Transcript', margin, yPos);
    yPos += 10;

    // Date
    doc.setFontSize(10);
    doc.setTextColor(87, 90, 136); // #575A88
    doc.setFont('helvetica', 'normal');
    doc.text(`Generated: ${new Date().toLocaleString()}`, margin, yPos);
    yPos += 10;

    // Draw a line
    doc.setDrawColor(0, 161, 125);
    doc.setLineWidth(0.5);
    doc.line(margin, yPos, pageWidth - margin, yPos);
    yPos += paragraphSpacing;

    // Process messages
    messagesToDownload.forEach((message, index) => {
      checkNewPage(20);

      // Message role header
      if (message.role === 'user') {
        doc.setFontSize(12);
        doc.setFont('helvetica', 'bold');
        doc.setTextColor(0, 161, 125); // #00A17D
        doc.text('User:', margin, yPos);
      } else if (message.role === 'assistant') {
        doc.setFontSize(12);
        doc.setFont('helvetica', 'bold');
        doc.setTextColor(0, 161, 125); // #00A17D
        doc.text('Assistant:', margin, yPos);
      } else if (message.role === 'system') {
        doc.setFontSize(10);
        doc.setFont('helvetica', 'italic');
        doc.setTextColor(87, 90, 136); // #575A88
        doc.text('System:', margin, yPos);
      } else if (message.role === 'error') {
        doc.setFontSize(10);
        doc.setFont('helvetica', 'bold');
        doc.setTextColor(218, 1, 1); // #da0101
        doc.text('Error:', margin, yPos);
      }
      yPos += lineHeight;

      // Message content with better markdown handling
      const content = message.content || '';
      
      // Process content line by line to preserve structure
      const lines = content.split('\n');
      let processedLines = [];
      let tableRows = [];
      let tableHeaders = [];
      let hasTableContent = false;
      
      // Helper function to check if a line is a table row
      const isTableRow = (line) => {
        if (!line.includes('|')) return false;
        const parts = line.split('|').map(p => p.trim()).filter(p => p);
        return parts.length >= 2; // At least 2 columns
      };
      
      // Helper function to check if a line is a table separator
      const isTableSeparator = (line) => {
        return line.match(/^\|?[\s\-:]+\|[\s\-:]+\|/);
      };
      
      // Helper function to check if a line is clearly not part of a table (headers, lists, etc.)
      const isNonTableContent = (line) => {
        if (!line) return false;
        // Headers
        if (line.match(/^#{1,6}\s+/)) return true;
        // Lists
        if (line.match(/^[-*+]\s+/) || line.match(/^\d+\.\s+/)) return true;
        // Horizontal rule
        if (line.match(/^---$/)) return true;
        return false;
      };
      
      // Helper function to find next table row (looking ahead)
      const findNextTableRow = (startIndex, maxLookAhead = 5) => {
        for (let i = startIndex + 1; i < lines.length && i <= startIndex + maxLookAhead; i++) {
          const nextLine = lines[i].trim();
          if (nextLine === '') continue; // Skip empty lines
          if (isTableRow(nextLine) && !isTableSeparator(nextLine)) {
            return true;
          }
          // If we hit clear non-table content, stop looking
          if (isNonTableContent(nextLine)) {
            return false;
          }
        }
        return false;
      };
      
      // Helper function to close current table if it exists
      const closeTable = () => {
        if (tableHeaders.length > 0 || tableRows.length > 0) {
          processedLines.push({ type: 'table', headers: tableHeaders, rows: tableRows });
          tableHeaders = [];
          tableRows = [];
          hasTableContent = false;
        }
      };
      
      lines.forEach((line, lineIndex) => {
        let processedLine = line.trim();
        const originalLine = line; // Keep original for better detection
        
        // Check for table row (contains |)
        if (isTableRow(processedLine)) {
          // Check if it's a table separator (---|)
          if (isTableSeparator(processedLine)) {
            // This is a table separator, skip it but mark that we have table content
            hasTableContent = true;
            return; // Skip separator lines
          } else {
            // This is a table row
            const cells = processedLine.split('|').map(cell => cell.trim()).filter(cell => cell);
            if (cells.length > 0) {
              if (tableHeaders.length === 0 && !hasTableContent) {
                // First row is header
                tableHeaders = cells;
                hasTableContent = true;
              } else {
                tableRows.push(cells);
                hasTableContent = true;
              }
              return; // Don't process as regular text
            }
          }
        } else {
          // Not a table row - check if we need to close the table
          // Be VERY conservative - only close when absolutely certain
          if (hasTableContent) {
            if (processedLine === '') {
              // Empty line - look ahead aggressively (up to 10 lines) to see if more table rows are coming
              const foundNextTableRow = findNextTableRow(lineIndex, 10);
              
              if (foundNextTableRow) {
                // More table rows coming, continue the table (ignore empty line)
                return; // Don't add blank, just continue
              } else {
                // No more table rows coming after extensive look-ahead, close the table
                closeTable();
                processedLines.push({ type: 'blank' });
                return;
              }
            } else {
              // Non-empty non-table line
              // Only close if it's clearly non-table content (headers, lists, etc.)
              if (isNonTableContent(processedLine)) {
                // Double-check: look ahead one more time to be absolutely sure
                const foundNextTableRow = findNextTableRow(lineIndex, 3);
                if (!foundNextTableRow) {
                  // This is clearly not part of a table, close it
                  closeTable();
                } else {
                  // Table continues, skip this line
                  return;
                }
              } else {
                // This line might be part of table formatting or continuation
                // Look ahead very aggressively (up to 10 lines) to see if table continues
                const foundNextTableRow = findNextTableRow(lineIndex, 10);
                
                if (!foundNextTableRow) {
                  // After extensive look-ahead, no more table rows coming, close the table
                  closeTable();
                } else {
                  // Table continues, skip this line (might be formatting/whitespace)
                  return;
                }
              }
            }
          }
        }
        
        // Headers (check in order from most specific to least specific)
        if (processedLine.match(/^####\s+(.+)$/)) {
          let headerText = processedLine.replace(/^####\s+/, '');
          // Remove markdown formatting from headers
          headerText = headerText
            .replace(/\*\*(.*?)\*\*/g, '$1') // Bold
            .replace(/\*(.*?)\*/g, '$1') // Italic
            .replace(/`([^`]+)`/g, '$1') // Inline code
            .trim();
          processedLines.push({ type: 'h4', text: headerText });
        } else if (processedLine.match(/^###\s+(.+)$/)) {
          let headerText = processedLine.replace(/^###\s+/, '');
          // Remove markdown formatting from headers
          headerText = headerText
            .replace(/\*\*(.*?)\*\*/g, '$1') // Bold
            .replace(/\*(.*?)\*/g, '$1') // Italic
            .replace(/`([^`]+)`/g, '$1') // Inline code
            .trim();
          processedLines.push({ type: 'h3', text: headerText });
        } else if (processedLine.match(/^##\s+(.+)$/)) {
          let headerText = processedLine.replace(/^##\s+/, '');
          // Remove markdown formatting from headers
          headerText = headerText
            .replace(/\*\*(.*?)\*\*/g, '$1') // Bold
            .replace(/\*(.*?)\*/g, '$1') // Italic
            .replace(/`([^`]+)`/g, '$1') // Inline code
            .trim();
          processedLines.push({ type: 'h2', text: headerText });
        } else if (processedLine.match(/^#\s+(.+)$/)) {
          let headerText = processedLine.replace(/^#\s+/, '');
          // Remove markdown formatting from headers
          headerText = headerText
            .replace(/\*\*(.*?)\*\*/g, '$1') // Bold
            .replace(/\*(.*?)\*/g, '$1') // Italic
            .replace(/`([^`]+)`/g, '$1') // Inline code
            .trim();
          processedLines.push({ type: 'h1', text: headerText });
        }
        // Lists
        else if (processedLine.match(/^[-*+]\s+(.+)$/)) {
          let listText = processedLine.replace(/^[-*+]\s+/, '');
          // Remove all markdown formatting from list items
          listText = listText
            .replace(/\*\*(.*?)\*\*/g, '$1') // Bold
            .replace(/\*(.*?)\*/g, '$1') // Italic
            .replace(/`([^`]+)`/g, '$1') // Inline code
            .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1') // Links
            .replace(/\s*\[\d+\]\s*/g, ' '); // Citations
          const cleanedListText = listText.trim();
          processedLines.push({ type: 'bullet', text: cleanedListText });
        } else if (processedLine.match(/^\d+\.\s+(.+)$/)) {
          let listText = processedLine.replace(/^\d+\.\s+/, '');
          // Remove all markdown formatting from numbered list items
          listText = listText
            .replace(/\*\*(.*?)\*\*/g, '$1') // Bold
            .replace(/\*(.*?)\*/g, '$1') // Italic
            .replace(/`([^`]+)`/g, '$1') // Inline code
            .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1') // Links
            .replace(/\s*\[\d+\]\s*/g, ' '); // Citations
          const cleanedListText = listText.trim();
          processedLines.push({ type: 'numbered', text: cleanedListText });
        }
        // Horizontal rule
        else if (processedLine.match(/^---$/)) {
          processedLines.push({ type: 'hr' });
        }
        // Regular text
        else if (processedLine) {
          // Clean up markdown but keep structure
          processedLine = processedLine
            .replace(/\*\*(.*?)\*\*/g, '$1') // Bold
            .replace(/\*(.*?)\*/g, '$1') // Italic
            .replace(/`([^`]+)`/g, '$1') // Inline code
            .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1') // Links
            .replace(/\s*\[\d+\]\s*/g, ' '); // Remove citation numbers like [7], [15]
          processedLine = processedLine.trim();
          if (processedLine) {
          processedLines.push({ type: 'text', text: processedLine });
          }
        } else {
          processedLines.push({ type: 'blank' });
        }
      });
      
      // Close any remaining table at the end
      closeTable();

      // Render processed lines
      processedLines.forEach((item) => {
        checkNewPage(15);
        
        if (item.type === 'h1') {
          doc.setFontSize(16);
          doc.setFont('helvetica', 'bold');
          doc.setTextColor(0, 161, 125);
          const hHeight = addWrappedText(item.text, margin, yPos, maxWidth, 16, [0, 161, 125]);
          yPos += hHeight + 3;
        } else if (item.type === 'h2') {
          doc.setFontSize(14);
          doc.setFont('helvetica', 'bold');
          doc.setTextColor(0, 161, 125);
          const hHeight = addWrappedText(item.text, margin, yPos, maxWidth, 14, [0, 161, 125]);
          yPos += hHeight + 3;
        } else if (item.type === 'h3') {
          doc.setFontSize(12);
          doc.setFont('helvetica', 'bold');
          doc.setTextColor(0, 161, 125);
          const hHeight = addWrappedText(item.text, margin, yPos, maxWidth, 12, [0, 161, 125]);
          yPos += hHeight + 2;
        } else if (item.type === 'h4') {
          doc.setFontSize(11);
          doc.setFont('helvetica', 'bold');
          doc.setTextColor(0, 161, 125);
          const hHeight = addWrappedText(item.text, margin, yPos, maxWidth, 11, [0, 161, 125]);
          yPos += hHeight + 2;
        } else if (item.type === 'bullet') {
          doc.setFontSize(10);
          doc.setFont('helvetica', 'normal');
          doc.setTextColor(59, 56, 56);
          const bulletText = `• ${item.text}`;
          const bHeight = addWrappedText(bulletText, margin + 5, yPos, maxWidth - 5, 10, [59, 56, 56]);
          yPos += bHeight + 1;
        } else if (item.type === 'numbered') {
          doc.setFontSize(10);
          doc.setFont('helvetica', 'normal');
          doc.setTextColor(59, 56, 56);
          const numText = item.text;
          const nHeight = addWrappedText(numText, margin + 10, yPos, maxWidth - 10, 10, [59, 56, 56]);
          yPos += nHeight + 1;
        } else if (item.type === 'hr') {
          doc.setDrawColor(0, 161, 125, 30);
          doc.setLineWidth(0.3);
          doc.line(margin, yPos, pageWidth - margin, yPos);
          yPos += 3;
        } else if (item.type === 'table') {
          // Render table
          const tableHeaders = item.headers || [];
          const tableRows = item.rows || [];
          const numCols = Math.max(tableHeaders.length, tableRows.length > 0 ? Math.max(...tableRows.map(r => r.length)) : 0);
          
          if (numCols > 0) {
            const colWidth = maxWidth / numCols;
            const cellPadding = 3;
            const baseRowHeight = 8;
            const tableStartY = yPos;
            
            // Always render header if we have headers, or if we have rows but no headers, use first row as header
            let headersToRender = tableHeaders;
            let rowsToRender = tableRows;
            
            // If no headers but we have rows, use first row as header
            if (headersToRender.length === 0 && rowsToRender.length > 0) {
              headersToRender = rowsToRender[0];
              rowsToRender = rowsToRender.slice(1);
            }
            
            // Only render header if we have headers
            if (headersToRender.length > 0) {
              // Calculate header height
              checkNewPage(baseRowHeight + 10);
              let headerHeight = baseRowHeight;
              headersToRender.forEach((header) => {
                const headerText = header.replace(/\*\*/g, '').replace(/\*/g, '').replace(/`/g, ''); // Remove markdown
                const headerLines = doc.splitTextToSize(headerText, colWidth - (cellPadding * 2));
                headerHeight = Math.max(headerHeight, headerLines.length * 4 + 4);
              });
              
              // Draw table header background (dark green background)
              doc.setFillColor(0, 161, 125); // Full color, not transparent
              doc.rect(margin, yPos, maxWidth, headerHeight, 'F');
              
              // Draw table header text (white text on dark background)
              doc.setFontSize(9);
              doc.setFont('helvetica', 'bold');
              doc.setTextColor(255, 255, 255); // White text
              headersToRender.forEach((header, colIndex) => {
                const xPos = margin + (colIndex * colWidth);
                const headerText = header.replace(/\*\*/g, '').replace(/\*/g, '').replace(/`/g, ''); // Remove markdown
                const headerLines = doc.splitTextToSize(headerText, colWidth - (cellPadding * 2));
                doc.text(headerLines, xPos + cellPadding, yPos + 5);
              });
              
              // Draw header border
              doc.setDrawColor(0, 161, 125, 50);
              doc.setLineWidth(0.3);
              doc.line(margin, yPos + headerHeight, margin + maxWidth, yPos + headerHeight);
              yPos += headerHeight + 1;
            }
            
            // Draw table rows
            rowsToRender.forEach((row) => {
              // Calculate row height based on content
              let rowHeight = baseRowHeight;
              row.forEach((cell) => {
                const cellText = cell.replace(/\*\*/g, '').replace(/\*/g, '').replace(/`/g, ''); // Remove markdown
                const cellLines = doc.splitTextToSize(cellText, colWidth - (cellPadding * 2));
                rowHeight = Math.max(rowHeight, cellLines.length * 4 + 4);
              });
              
              checkNewPage(rowHeight + 3);
              
              doc.setFontSize(8);
              doc.setFont('helvetica', 'normal');
              doc.setTextColor(59, 56, 56);
              
              row.forEach((cell, colIndex) => {
                const xPos = margin + (colIndex * colWidth);
                const cellText = cell.replace(/\*\*/g, '').replace(/\*/g, '').replace(/`/g, ''); // Remove markdown
                const cellLines = doc.splitTextToSize(cellText, colWidth - (cellPadding * 2));
                doc.text(cellLines, xPos + cellPadding, yPos + 4);
              });
              
              // Draw row border
              doc.setDrawColor(0, 161, 125, 20);
              doc.setLineWidth(0.1);
              doc.line(margin, yPos + rowHeight, margin + maxWidth, yPos + rowHeight);
              yPos += rowHeight;
            });
            
            // Removed outer table border to prevent visual separation when tables are split
            
            yPos += 5; // Space after table
          }
        } else if (item.type === 'text') {
          doc.setFontSize(10);
          doc.setFont('helvetica', 'normal');
          doc.setTextColor(59, 56, 56);
          const tHeight = addWrappedText(item.text, margin, yPos, maxWidth, 10, [59, 56, 56]);
          yPos += tHeight + 2;
        } else if (item.type === 'blank') {
          yPos += 3;
        }
      });
      
      yPos += paragraphSpacing;

      // Sources
      if (message.sources && Array.isArray(message.sources) && message.sources.length > 0) {
        checkNewPage(15);
        doc.setFontSize(10);
        doc.setFont('helvetica', 'bold');
        doc.setTextColor(0, 161, 125); // #00A17D
        doc.text('Sources:', margin, yPos);
        yPos += lineHeight;

        message.sources.forEach((source, sourceIndex) => {
          checkNewPage(10);
          doc.setFontSize(9);
          doc.setFont('helvetica', 'normal');
          doc.setTextColor(87, 90, 136); // #575A88
          const sourceText = `[${source.id || sourceIndex + 1}] ${source.title || 'Document'}`;
          const sourceHeight = addWrappedText(sourceText, margin + 5, yPos, maxWidth - 5, 9, [87, 90, 136]);
          yPos += sourceHeight + 2;
        });
        yPos += paragraphSpacing;
      }

      // Follow-up questions
      if (message.followupQuestions && Array.isArray(message.followupQuestions) && message.followupQuestions.length > 0) {
        checkNewPage(15);
        doc.setFontSize(10);
        doc.setFont('helvetica', 'bold');
        doc.setTextColor(0, 161, 125); // #00A17D
        doc.text('Suggested follow-up questions:', margin, yPos);
        yPos += lineHeight;

        message.followupQuestions.forEach((question) => {
          checkNewPage(8);
          doc.setFontSize(9);
          doc.setFont('helvetica', 'italic');
          doc.setTextColor(59, 56, 56); // #3B3838
          const qHeight = addWrappedText(`• ${question}`, margin + 5, yPos, maxWidth - 5, 9, [59, 56, 56]);
          yPos += qHeight + 2;
        });
        yPos += paragraphSpacing;
      }

      // Timestamp
      if (message.timestamp) {
        checkNewPage(5);
        doc.setFontSize(8);
        doc.setFont('helvetica', 'italic');
        doc.setTextColor(87, 90, 136); // #575A88
        doc.text(formatTime(new Date(message.timestamp)), margin, yPos);
        yPos += 5;
      }

      // Separator line between messages
      if (index < messages.length - 1) {
        checkNewPage(5);
        doc.setDrawColor(0, 161, 125, 30);
        doc.setLineWidth(0.2);
        doc.line(margin, yPos, pageWidth - margin, yPos);
        yPos += paragraphSpacing + 5;
      }
    });

    // Save PDF
    const filename = `conversation-${new Date().toISOString().split('T')[0]}.pdf`;
    doc.save(filename);
  };

  return (
    <div 
      className="flex flex-col min-h-[calc(100vh-4rem)] relative"
      style={{
        backgroundImage: `url('/Copy of i4di-cover-2.jpg')`,
        backgroundSize: 'cover',
        backgroundPosition: 'center',
        backgroundAttachment: 'fixed'
      }}
    >
      {/* Light overlay to make the background subtle */}
      <div className="absolute inset-0 bg-white/85"></div>
      {/* Messages Container */}
      <div className="flex-1 overflow-y-auto px-4 py-6 relative z-10">
        <div className="max-w-4xl mx-auto space-y-6">
          {messages.length === 0 && (
            <div className="text-center py-12">
              <div className="inline-block mb-4">
                <img 
                  src="/Copy of i4di_chevron smaller (1).png" 
                  alt="I4DI" 
                  className="w-16 h-16 object-contain"
                />
              </div>
              <h3 className="text-lg font-medium text-[#00A17D] mb-2 font-primary font-semibold">Start a conversation</h3>
              <p className="text-[#3B3838] font-secondary">Ask me anything about your documents</p>
            </div>
          )}

          {messages.map((message, index) => {
            const messageId = message.id || message.relatedMessageId;
            const steps = messageId ? statusStepsByMessage[messageId] || [] : [];
            const hasSteps = steps.length > 0;
            const isExpanded = expandedStatusMessages.has(messageId || '');
            
            // Check if this is the last user message and we're currently loading
            const isCurrentUserMessage = message.role === 'user' && message.id === currentMessageIdRef.current;
            const showActiveStatusSteps = isCurrentUserMessage && isLoading && statusSteps.length > 0;
            
            return (
              <div key={index} className="space-y-2">
                <div
                  className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-3xl ${
                      message.role === 'user'
                        ? 'bg-gradient-to-r from-[#00A17D] to-[#00A17D]/90 text-white'
                        : message.role === 'system'
                        ? 'bg-[#3B3838]/10 text-[#3B3838]'
                        : message.role === 'error'
                        ? 'bg-[#da0101]/10 text-[#da0101] border border-[#da0101]/20'
                        : 'bg-white text-[#3B3838] shadow-md'
                    } rounded-lg px-5 py-4`}
                  >
                <div className="flex items-start gap-3">
                  {message.role === 'assistant' && (
                    <div className="flex-shrink-0 w-8 h-8 bg-[#00A17D]/10 rounded-full flex items-center justify-center">
                      <svg className="w-5 h-5 text-[#00A17D]" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M9.75 17L9 20l-1 1h8l-1-1-.75-3M3 13h18M5 17h14a2 2 0 002-2V5a2 2 0 00-2-2H5a2 2 0 00-2 2v10a2 2 0 002 2z" />
                      </svg>
                    </div>
                  )}
                  <div className="flex-1 min-w-0">
                    {/* Process Steps at the top of assistant message - Collapsible */}
                    {message.role === 'assistant' && hasSteps && (
                      <div className="mb-4 pb-4 border-b border-[#00A17D]/20">
                        <button
                          onClick={() => {
                            setExpandedStatusMessages(prev => {
                              const newSet = new Set(prev);
                              if (newSet.has(messageId || '')) {
                                newSet.delete(messageId || '');
                              } else {
                                newSet.add(messageId || '');
                              }
                              return newSet;
                            });
                          }}
                          className="w-full text-left flex items-center justify-between mb-2 hover:bg-[#00A17D]/5 -mx-2 px-2 py-1 rounded transition-colors"
                        >
                          <span className="text-xs font-medium text-[#3B3838] font-secondary">
                            Process steps ({steps.length})
                          </span>
                          <svg
                            className={`w-4 h-4 text-[#575A88] transition-transform ${isExpanded ? 'rotate-180' : ''}`}
                            fill="none"
                            stroke="currentColor"
                            viewBox="0 0 24 24"
                          >
                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
                          </svg>
                        </button>
                        
                        {isExpanded && (
                          <div className="space-y-2">
                            {steps.map((step, stepIndex) => (
                              <div key={stepIndex} className="flex items-start gap-3">
                                {/* Connecting line */}
                                <div className="flex flex-col items-center">
                                  <div className="w-2 h-2 rounded-full mt-1.5 bg-[#00A17D]/50"></div>
                                  {stepIndex < steps.length - 1 && (
                                    <div className="w-0.5 h-6 bg-[#00A17D]/20 mt-1"></div>
                                  )}
                                </div>
                                <div className="flex-1 pt-0.5">
                                  <p className="text-xs text-[#575A88] font-secondary">{step}</p>
                                </div>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                    
                    <div 
                      className="markdown-content text-[#3B3838]"
                      style={{ 
                        lineHeight: '1.7',
                        fontSize: '0.9375rem'
                      }}
                    >
                      <ReactMarkdown 
                        components={markdownComponents}
                        remarkPlugins={[remarkGfm]}
                      >
                        {message.content}
                      </ReactMarkdown>
                    </div>

                    {message.sources && Array.isArray(message.sources) && message.sources.length > 0 && (
                      <div className="mt-4 border-t border-[#00A17D]/20 pt-3">
                        <p className="text-xs font-semibold text-[#575A88] mb-2 font-secondary">Sources:</p>
                        <div className="space-y-2">
                          {message.sources.map((source, idx) => (
                            <div key={source.id || idx} className="text-xs bg-[#00A17D]/5 rounded p-2">
                              <div className="flex items-start justify-between">
                                <div className="flex-1">
                                  <span className="font-medium text-[#00A17D]">[{source.id || idx + 1}]</span>
                                  <span className="ml-2 text-[#3B3838] font-secondary">{source.title || 'Document'}</span>
                                  {source.url && (
                                    <a
                                      href={source.url}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="ml-2 text-[#00A17D] hover:text-[#00A17D]/80"
                                    >
                                      View
                                    </a>
                                  )}
                                </div>
                                {source.score && <span className="text-[#575A88] text-xs font-secondary">{source.score.toFixed(3)}</span>}
                              </div>
                              {source.excerpt && <p className="text-[#3B3838] mt-1 font-secondary">{source.excerpt}</p>}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    <div className="text-xs text-[#575A88] mt-2 font-secondary">{formatTime(message.timestamp)}</div>
                  </div>
                </div>
              </div>
            </div>
            
            {/* Follow-up Questions - Below final output */}
            {message.role === 'assistant' && message.followupQuestions && message.followupQuestions.length > 0 && (
              <div className="flex justify-start mt-3">
                <div className="max-w-3xl w-full">
                  <p className="text-xs text-[#575A88] mb-2 font-medium font-secondary">Suggested follow-up questions:</p>
                  <div className="flex flex-wrap gap-2 fade-in-up">
                    {message.followupQuestions.map((question, qIndex) => (
                      <button
                        key={qIndex}
                        onClick={() => {
                          // Submit the question directly
                          handleSubmit({
                            preventDefault: () => {}
                          }, question);
                        }}
                        className="text-xs px-4 py-2 bg-gradient-to-r from-[#2A1055] via-[#575A88] to-[#2A1055]/90 hover:from-[#2A1055]/90 hover:via-[#575A88] hover:to-[#2A1055] text-white rounded-xl border border-[#2A1055]/60 shadow-sm hover:shadow-lg transition-all cursor-pointer font-secondary"
                        title="Click to ask this question"
                      >
                        {question}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}
            
            {/* Perplexity-style connected status steps - shown after user message while loading */}
            {showActiveStatusSteps && (
              <div className="flex justify-start">
                <div className="max-w-3xl w-full bg-white rounded-lg px-5 py-4 shadow-sm border border-[#00A17D]/20">
                  <div className="space-y-2">
                    {statusSteps.map((step, stepIndex) => (
                      <div key={stepIndex} className="flex items-start gap-3">
                        {/* Connecting line */}
                        <div className="flex flex-col items-center">
                          <div className={`w-2 h-2 rounded-full mt-1.5 ${
                            stepIndex === statusSteps.length - 1 ? 'bg-[#00A17D] animate-pulse' : 'bg-[#00A17D]/50'
                          }`}></div>
                          {stepIndex < statusSteps.length - 1 && (
                            <div className="w-0.5 h-6 bg-[#00A17D]/20 mt-1"></div>
                          )}
                        </div>
                        <div className="flex-1 pt-0.5">
                          <p className="text-sm text-[#3B3838] font-secondary">{step}</p>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
            
          </div>
          );
          })}

          {/* Show current streaming status if no steps yet */}
          {isLoading && statusSteps.length === 0 && streamingStatus && (
            <div className="flex justify-start">
              <div className="bg-white rounded-lg px-5 py-4 shadow-md">
                <div className="flex items-center gap-3">
                  <svg className="animate-spin h-5 w-5 text-[#00A17D]" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                  </svg>
                  <span className="text-sm text-[#3B3838] font-secondary">{streamingStatus}</span>
                </div>
              </div>
            </div>
          )}

          <div ref={messagesEndRef} />
        </div>
      </div>

      {/* Uploaded Files Bar */}
      {uploadedFiles.length > 0 && (
        <div className="bg-white border-t border-[#00A17D]/20 px-4 py-2 relative z-10">
          <div className="max-w-4xl mx-auto">
            <div className="flex items-center gap-2 flex-wrap justify-between">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-xs text-[#575A88] font-secondary">Uploaded:</span>
                {uploadedFiles.map((file, index) => (
                  <div key={file.id} className="inline-flex items-center gap-1 bg-[#00A17D]/10 text-[#00A17D] px-2 py-1 rounded text-xs font-secondary">
                    <svg className="w-3 h-3" fill="currentColor" viewBox="0 0 20 20">
                      <path d="M8 4a3 3 0 00-3 3v4a5 5 0 0010 0V7a1 1 0 112 0v4a7 7 0 11-14 0V7a5 5 0 0110 0v4a3 3 0 11-6 0V7a1 1 0 012 0v4a1 1 0 102 0V7a3 3 0 00-3-3z" />
                    </svg>
                    <span>{file.filename}</span>
                    <span className="text-[#00A17D]/80">({file.num_pages || '?'} pages)</span>
                    <button
                      onClick={() => {
                        const newFiles = uploadedFiles.filter((_, i) => i !== index);
                        setUploadedFiles(newFiles);
                        setMessages([...messages, {
                          role: 'system',
                          content: `File removed: ${file.filename}`,
                          timestamp: new Date()
                        }]);
                      }}
                      className="ml-1 text-[#00A17D] hover:text-[#00A17D]/80"
                      title="Remove file"
                    >
                      <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                      </svg>
                    </button>
                  </div>
                ))}
              </div>
              <div className="text-xs text-[#575A88] font-secondary">
                <span className={uploadedFiles.reduce((sum, f) => sum + (f.num_pages || 0), 0) >= WARNING_PAGES ? 'text-[#da0101] font-semibold' : 'text-[#575A88]'}>
                  {uploadedFiles.reduce((sum, f) => sum + (f.num_pages || 0), 0)}/{MAX_PAGES} pages
                </span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Input Area */}
      <div className="bg-transparent border-t border-transparent px-4 py-4 relative z-10">
        <div className="max-w-4xl mx-auto">
          {/* Download Buttons - Only show if there are messages */}
          {messages.length > 0 && (
            <div className="flex justify-end gap-3 mb-3">
              <button
                type="button"
                onClick={() => downloadConversationAsPDF(true).catch(err => {
                  console.error('Error generating PDF:', err);
                  alert('Error generating PDF. Please try again.');
                })}
                className="flex items-center gap-2 px-4 py-2 bg-white border-2 border-[#00A17D] text-[#00A17D] hover:bg-[#00A17D]/5 rounded-lg transition-colors duration-200 font-secondary text-sm"
                title="Download last conversation as PDF"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 10v6m0 0l-3-3m3 3l3-3m2 8H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                Last Conversation
              </button>
              <button
                type="button"
                onClick={() => downloadConversationAsPDF(false).catch(err => {
                  console.error('Error generating PDF:', err);
                  alert('Error generating PDF. Please try again.');
                })}
                className="flex items-center gap-2 px-4 py-2 bg-[#00A17D] hover:bg-[#00A17D]/90 text-white rounded-lg transition-colors duration-200 font-secondary text-sm shadow-sm"
                title="Download entire conversation as PDF"
              >
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M12 10v6m0 0l-3-3m3 3l3-3m2 8H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                All Conversations
              </button>
            </div>
          )}
          <form onSubmit={handleSubmit} className="flex items-end gap-3">
            <input
              type="file"
              ref={fileInputRef}
              onChange={handleFileUpload}
              accept=".pdf,.docx,.txt"
              className="hidden"
            />
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                disabled={isUploading}
                className="flex-shrink-0 px-4 py-3 bg-[#00A17D]/10 hover:bg-[#00A17D]/20 text-[#00A17D] rounded-lg transition-colors duration-200 disabled:opacity-50 font-secondary"
                title="Upload file"
              >
                {isUploading ? (
                  <svg className="animate-spin h-5 w-5" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                  </svg>
                ) : (
                  <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M15.172 7l-6.586 6.586a2 2 0 102.828 2.828l6.414-6.586a4 4 0 00-5.656-5.656l-6.415 6.585a6 6 0 108.486 8.486L20.5 13" />
                  </svg>
                )}
              </button>
              
              {/* Info Button */}
              <div className="relative" ref={uploadInfoRef}>
                <button
                  type="button"
                  onClick={() => setShowUploadInfo(!showUploadInfo)}
                  className="flex-shrink-0 p-2 text-[#575A88] hover:text-[#00A17D] rounded-lg hover:bg-[#00A17D]/10 transition-colors"
                  title="Upload limits information"
                >
                  <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M13 16h-1v-4h-1m1-4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z" />
                  </svg>
                </button>
                
                {/* Info Tooltip/Modal */}
                {showUploadInfo && (
                  <div className="absolute bottom-full right-0 mb-2 w-80 max-w-[calc(100vw-2rem)] bg-white rounded-lg shadow-xl border border-[#00A17D]/20 p-4 z-50">
                    <div className="flex items-start justify-between mb-3">
                      <h3 className="text-sm font-semibold text-[#00A17D] font-primary">Document Upload Limits</h3>
                      <button
                        onClick={() => setShowUploadInfo(false)}
                        className="text-[#575A88] hover:text-[#00A17D]"
                      >
                        <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M6 18L18 6M6 6l12 12" />
                        </svg>
                      </button>
                    </div>
                    
                    <div className="space-y-3 text-xs text-[#3B3838] font-secondary">
                      <div>
                        <p className="font-medium text-[#00A17D] mb-2 font-primary">Estimated Document Capacity:</p>
                        <div className="space-y-1.5">
                          <div className="flex justify-between">
                            <span>Small docs (~5-10 pages):</span>
                            <span className="font-semibold">~90-100 documents</span>
                          </div>
                          <div className="flex justify-between">
                            <span>Medium docs (~20-30 pages):</span>
                            <span className="font-semibold">~18-20 documents</span>
                          </div>
                          <div className="flex justify-between">
                            <span>Large docs (~100+ pages):</span>
                            <span className="font-semibold">~4-5 documents</span>
                          </div>
                        </div>
                        <p className="text-[#575A88] mt-2 italic">Total capacity: ~960 pages</p>
                      </div>
                      
                      <div className="border-t border-[#00A17D]/20 pt-2">
                        <p className="font-medium text-[#00A17D] mb-1 font-primary">File Requirements:</p>
                        <ul className="list-disc list-inside space-y-1 ml-2">
                          <li>Formats: PDF, DOCX, TXT</li>
                          <li>Max size per file: 10MB</li>
                          <li>Total capacity depends on document sizes</li>
                        </ul>
                      </div>
                      
                      <div className="bg-[#00A17D]/10 border border-[#00A17D]/30 rounded p-2 mt-2">
                        <p className="text-[#00A17D] text-xs font-secondary">
                          <strong>Note:</strong> The system will automatically manage context and may use only uploaded documents or combine them with RAG results based on relevance.
                        </p>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>

            <div className="flex-1">
              <div className="relative">
                <textarea
                  ref={textareaRef}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault();
                      handleSubmit(e);
                    }
                  }}
                  placeholder="Ask me anything..."
                  rows={1}
                  style={{ minHeight: '96px', maxHeight: '240px' }}
                  className="w-full pr-16 pl-4 py-3 border border-[#00A17D]/30 rounded-2xl focus:ring-2 focus:ring-[#00A17D] focus:border-[#00A17D] focus:outline-none resize-none font-secondary bg-white shadow-[0_2px_6px_rgba(0,0,0,0.03)] overflow-hidden"
                  disabled={isLoading}
                />
                <button
                  type="submit"
                  disabled={isLoading || !input.trim()}
                  className={`absolute bottom-2.5 right-2.5 w-11 h-11 rounded-full flex items-center justify-center transition-all duration-200 focus:outline-none ${
                    isLoading || !input.trim()
                      ? 'bg-[#3B3838]/15 text-[#3B3838]/40 cursor-not-allowed'
                      : 'bg-[#2A1055] text-white hover:bg-[#00A17D] hover:shadow-lg'
                  }`}
                  aria-label="Send message"
                >
                  {isLoading ? (
                    <svg className="animate-spin h-4 w-4" viewBox="0 0 24 24" fill="none">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                    </svg>
                  ) : (
                    <svg className="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 5v14m0 0l-5-5m5 5l5-5" />
                    </svg>
                  )}
                </button>
              </div>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}

export default Chat;
