import React, { useEffect, useState, useRef } from "react";
import { useSelector } from "react-redux";
import ReactMarkdown from "react-markdown";
import { 
  FiArrowLeft, 
  FiSend, 
  FiUser, 
  FiMessageCircle, 
  FiClock, 
  FiEdit3,
  FiX,
  FiChevronDown,
  FiPlus,
  FiSettings,
  FiTrash2
} from "react-icons/fi";
import type { RootState } from "../store";
import api from "../api/client";

interface Receiver {
  email: string;
  name: string;
}

interface HistoryUser {
  contact: string;
  last_message: string;
  message_count: number;
  unread_count: number; // Added unread_count
}

interface Message {
  id: number;
  sender: string;
  receiver: string;
  message: string;
  media_ids: number[];
  created_at: string;
  thread_id?: string;
}

interface GmailAccount {
  id: number;
  email: string;
  display_name: string;
  is_active: boolean;
  is_connected: boolean;
  created_at: string;
}

const GmailPage: React.FC = () => {
  const [receivers, setReceivers] = useState<Receiver[]>([]);
  const [selectedReceiver, setSelectedReceiver] = useState<Receiver | null>(null);
  const [historyUsers, setHistoryUsers] = useState<HistoryUser[]>([]);
  const [selectedContact, setSelectedContact] = useState<HistoryUser | null>(null);
  const [conversation, setConversation] = useState<Message[]>([]);
  const conversationInterval = useRef<ReturnType<typeof setInterval> | null>(null);
  const [loading, setLoading] = useState(false);
  const [sending, setSending] = useState(false);
  const [newMessage, setNewMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  
  // New message modal
  const [showNewMessageModal, setShowNewMessageModal] = useState(false);
  const [newMessageReceiver, setNewMessageReceiver] = useState("");
  const [newMessageContent, setNewMessageContent] = useState("");
  const [sendingNewMessage, setSendingNewMessage] = useState(false);
  
  // Dropdown and Gmail management
  const [showDropdown, setShowDropdown] = useState(false);
  const [showGmailManagement, setShowGmailManagement] = useState(false);
  const [gmailAccounts, setGmailAccounts] = useState<GmailAccount[]>([]);
  const [connectingGmail, setConnectingGmail] = useState(false);

  const currentUser = useSelector((state: RootState) => state.user.user);
  const isAdmin = currentUser?.role === 'admin';

  useEffect(() => {
    fetchReceivers();
    if (isAdmin) {
      fetchGmailAccounts();
    }
  }, [isAdmin]);

  const fetchReceivers = async () => {
    try {
      setLoading(true);
      const response = await api.get("/communicate/receivers");
      setReceivers(response.data);
      
      // If no Gmail accounts and user is admin, show management panel
      if (response.data.length === 0 && isAdmin) {
        setShowGmailManagement(true);
      }
    } catch (err: any) {
      setError("Failed to fetch receivers");
    } finally {
      setLoading(false);
    }
  };

  const fetchGmailAccounts = async () => {
    if (!isAdmin) return;
    
    try {
      const response = await api.get("/communicate/gmail/accounts");
      setGmailAccounts(response.data);
    } catch (error) {
      console.error('Error fetching Gmail accounts:', error);
    }
  };

  const connectNewGmailAccount = async () => {
    setConnectingGmail(true);
    try {
      const response = await api.get("/communicate/gmail/auth-url");
      console.log(response)
      const popup = window.open(
        response.data.auth_url,
        'gmail-auth',
        'width=500,height=600,scrollbars=yes,resizable=yes'
      );

      const checkClosed = setInterval(() => {
        if (popup?.closed) {
          clearInterval(checkClosed);
          setTimeout(() => {
            fetchGmailAccounts();
            fetchReceivers(); // Refresh receivers list
          }, 1000);
        }
      }, 1000);

      setTimeout(() => {
        clearInterval(checkClosed);
        if (popup && !popup.closed) {
          popup.close();
        }
      }, 300000);

    } catch (error) {
      console.error('Error connecting Gmail account:', error);
      setError('Failed to connect Gmail account');
    } finally {
      setConnectingGmail(false);
    }
  };

  const deleteGmailAccount = async (accountId: number) => {
    if (!confirm('Are you sure you want to remove this Gmail account?')) return;
    
    try {
      await api.delete(`/communicate/gmail/accounts/${accountId}`);
      fetchGmailAccounts();
      fetchReceivers(); // Refresh receivers list
    } catch (error) {
      console.error('Error deleting Gmail account:', error);
      setError('Failed to remove Gmail account');
    }
  };

  const fetchHistoryUsers = async (receiver: string) => {
    try {
      setLoading(true);
      setError(null);
      const response = await api.get(`/communicate/history-users/${receiver}`);
      setHistoryUsers(response.data);
    } catch (err: any) {
      setError("Failed to fetch history users");
    } finally {
      setLoading(false);
    }
  };

  const fetchConversation = async (receiver: string, contact: string, markRead = false) => {
    try {
      setLoading(true);
      setError(null);
    const response = await api.get(`/communicate/conversation/${receiver}/${contact}`);
    setConversation(response.data.messages);
      // Mark as read if requested
      if (markRead) {
        await api.post(`/communicate/conversation/${receiver}/${contact}/mark-read`);
        // Refresh history users to update unread badge
        fetchHistoryUsers(receiver);
      }
    } catch (err: any) {
      setError("Failed to fetch conversation");
    } finally {
      setLoading(false);
    }
  };

  const handleReceiverSelect = (receiver: Receiver) => {
    setSelectedReceiver(receiver);
    setSelectedContact(null);
    setConversation([]);
    setShowDropdown(false);
    fetchHistoryUsers(receiver.email);
  };

  const handleContactSelect = (contact: HistoryUser) => {
    setSelectedContact(contact);
    if (selectedReceiver) {
      fetchConversation(selectedReceiver.email, contact.contact, true);
      // Start auto-refresh for conversation
      if (conversationInterval.current) clearInterval(conversationInterval.current);
      conversationInterval.current = setInterval(() => {
        fetchConversation(selectedReceiver.email, contact.contact);
      }, 10000); // 10 seconds
    }
  };

  // Clear interval on unmount or when changing contact
  useEffect(() => {
    return () => {
      if (conversationInterval.current) clearInterval(conversationInterval.current);
    };
  }, [selectedContact, selectedReceiver]);

  const handleBackToReceivers = () => {
    setSelectedReceiver(null);
    setHistoryUsers([]);
    setSelectedContact(null);
    setConversation([]);
  };

  const handleBackToHistoryUsers = () => {
    setSelectedContact(null);
    setConversation([]);
  };

  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newMessage.trim() || !selectedReceiver || !selectedContact || sending) return;

    try {
      setSending(true);
      setError(null);
      // Find thread_id from the last message in the conversation (if any)
      let thread_id = "";
      if (conversation.length > 0 && conversation[conversation.length - 1].thread_id) {
        thread_id = conversation[conversation.length - 1].thread_id || "";
      }
      const response = await api.post("/communicate/send", {
        sender: selectedReceiver.email,
        receiver: selectedContact.contact,
        message: newMessage.trim(),
        thread_id,
        media_ids: []
      });
      setConversation(prev => [...prev, { ...response.data, thread_id }]);
      setNewMessage("");
    } catch (err: any) {
      setError("Failed to send message");
    } finally {
      setSending(false);
    }
  };

  const handleNewMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newMessageContent.trim() || !newMessageReceiver.trim() || !selectedReceiver || sendingNewMessage) return;

    try {
      setSendingNewMessage(true);
      setError(null);
      await api.post(`/communicate/new-message?sender=${selectedReceiver.email}`, {
        receiver: newMessageReceiver.trim(),
        message: newMessageContent.trim(),
        thread_id: "", // No thread_id for new message
        media_ids: []
      });
      setShowNewMessageModal(false);
      setNewMessageReceiver("");
      setNewMessageContent("");
      if (selectedReceiver) {
        fetchHistoryUsers(selectedReceiver.email);
      }
    } catch (err: any) {
      setError("Failed to send new message");
    } finally {
      setSendingNewMessage(false);
    }
  };

  const formatDate = (dateString: string) => {
    const date = new Date(dateString);
    const now = new Date();
    const diff = now.getTime() - date.getTime();
    const hours = Math.floor(diff / (1000 * 60 * 60));
    const days = Math.floor(hours / 24);

    if (days > 7) {
      return date.toLocaleDateString();
    } else if (days > 0) {
      return `${days} day${days > 1 ? 's' : ''} ago`;
    } else if (hours > 0) {
      return `${hours} hour${hours > 1 ? 's' : ''} ago`;
    } else {
      return 'Recently';
    }
  };

  if (loading && receivers.length === 0) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-center">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600 mx-auto mb-4"></div>
          <p className="text-gray-500">Loading...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="h-full bg-white rounded-lg shadow relative">
      {!selectedReceiver ? (
        // Receiver Selection View
        <div className="p-6">
          <div className="flex items-center justify-between mb-6">
            <div className="flex items-center gap-3">
              <FiMessageCircle className="text-blue-600" size={24} />
              <h1 className="text-2xl font-bold text-gray-900">Gmail Interface</h1>
            </div>
            
            {isAdmin && (
              <button
                onClick={() => setShowGmailManagement(!showGmailManagement)}
                className="flex items-center gap-2 px-3 py-2 text-gray-600 hover:text-gray-800 rounded-lg hover:bg-gray-100"
              >
                <FiSettings size={16} />
                Manage
              </button>
            )}
          </div>

          {error && (
            <div className="bg-red-50 border border-red-200 rounded-lg p-4 mb-6">
              <p className="text-red-800">{error}</p>
            </div>
          )}

          {/* Gmail Management Panel for Admin */}
          {isAdmin && showGmailManagement && (
            <div className="mb-6 p-4 bg-gray-50 rounded-lg border">
              <div className="flex items-center justify-between mb-4">
                <h3 className="font-semibold text-lg">Gmail Account Management</h3>
                <button
                  onClick={connectNewGmailAccount}
                  disabled={connectingGmail}
                  className="flex items-center gap-2 px-3 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 disabled:opacity-50"
                >
                  <FiPlus size={16} />
                  {connectingGmail ? 'Connecting...' : 'Add Gmail Account'}
                </button>
              </div>

              <div className="space-y-3">
                {gmailAccounts.length === 0 ? (
                  <p className="text-gray-500 text-center py-4">
                    No Gmail accounts connected. Add one to get started.
                  </p>
                ) : (
                  gmailAccounts.map((account) => (
                    <div key={account.id} className="flex items-center justify-between p-3 bg-white rounded border">
                      <div className="flex items-center gap-3">
                        <div className={`w-3 h-3 rounded-full ${account.is_connected ? 'bg-green-500' : 'bg-red-500'}`}></div>
                        <div>
                          <h4 className="font-medium">{account.display_name}</h4>
                          <p className="text-sm text-gray-500">{account.email}</p>
                        </div>
                      </div>
                      <button
                        onClick={() => deleteGmailAccount(account.id)}
                        className="p-2 text-red-600 hover:text-red-800"
                        title="Remove account"
                      >
                        <FiTrash2 size={16} />
                      </button>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}

          {/* Receivers List */}
          <div className="space-y-4">
            <h2 className="text-lg font-semibold text-gray-700 mb-4">
              {receivers.length === 0 ? 'No Gmail Accounts Connected' : 'Select Gmail Account'}
            </h2>
            
            {receivers.length === 0 ? (
              <div className="text-center py-8">
                <FiMessageCircle className="mx-auto text-gray-400 mb-4" size={48} />
                <p className="text-gray-500 mb-4">No Gmail accounts available for communication.</p>
                {isAdmin && (
                  <button
                    onClick={() => setShowGmailManagement(true)}
                    className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700"
                  >
                    Add Gmail Account
                  </button>
                )}
              </div>
            ) : (
              <div className="grid gap-3">
                {receivers.map((receiver) => (
                  <div
                    key={receiver.email}
                    onClick={() => handleReceiverSelect(receiver)}
                    className="p-4 border border-gray-200 rounded-lg hover:bg-gray-50 cursor-pointer transition-colors"
                  >
                    <div className="flex items-center gap-3">
                      <div className="w-10 h-10 bg-blue-100 rounded-full flex items-center justify-center">
                        <FiUser className="text-blue-600" size={20} />
                      </div>
                      <div>
                        <h3 className="font-medium text-gray-900">{receiver.name}</h3>
                        <p className="text-sm text-gray-500">{receiver.email}</p>
                        <p className="text-xs text-green-600">OAuth Connected</p>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : !selectedContact ? (
        // History Users View (existing code)
        <div className="h-full flex flex-col">
          {/* Header */}
          <div className="p-4 border-b border-gray-200 bg-gray-50">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <button
                  onClick={handleBackToReceivers}
                  className="p-2 hover:bg-gray-200 rounded-lg transition-colors"
                >
                  <FiArrowLeft size={20} />
                </button>
                <div className="flex items-center gap-3">
                  <div className="w-8 h-8 bg-blue-100 rounded-full flex items-center justify-center">
                    <FiUser className="text-blue-600" size={16} />
                  </div>
                  <div>
                    <h2 className="font-semibold text-gray-900">{selectedReceiver.name}</h2>
                    <p className="text-sm text-gray-500">{selectedReceiver.email}</p>
                  </div>
                </div>
              </div>
              <button
                onClick={() => setShowNewMessageModal(true)}
                className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
              >
                <FiEdit3 size={16} />
                New Message
              </button>
            </div>
          </div>

          {/* History Users List */}
          <div className="flex-1 overflow-y-auto p-4">
            {loading ? (
              <div className="text-center py-8">
                <div className="animate-spin rounded-full h-6 w-6 border-b-2 border-blue-600 mx-auto mb-2"></div>
                <p className="text-gray-500">Loading conversations...</p>
              </div>
            ) : historyUsers.length === 0 ? (
              <div className="text-center py-8">
                <FiMessageCircle className="mx-auto text-gray-400 mb-4" size={48} />
                <p className="text-gray-500">No conversations found.</p>
                <p className="text-sm text-gray-400 mt-2">Click "New Message" to start a conversation.</p>
              </div>
            ) : (
              <div className="space-y-3">
                <h3 className="text-lg font-semibold text-gray-700 mb-4">Conversations</h3>
                {historyUsers.map((user) => (
                  <div
                    key={user.contact}
                    onClick={() => handleContactSelect(user)}
                    className={`p-4 border border-gray-200 rounded-lg hover:bg-gray-50 cursor-pointer transition-colors flex items-center justify-between ${user.unread_count > 0 ? 'bg-blue-50 border-blue-300' : ''}`}
                  >
                    <div className="flex items-center gap-3">
                      <div className="w-10 h-10 bg-green-100 rounded-full flex items-center justify-center">
                        <FiUser className="text-green-600" size={20} />
                      </div>
                      <div>
                        <h4 className="font-medium text-gray-900">{user.contact}</h4>
                        <p className="text-sm text-gray-500">{user.message_count} messages</p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      {/* Show "New" badge if there are unread messages */}
                      {user.unread_count > 0 && (
                        <span className="bg-blue-500 text-white text-xs px-2 py-1 rounded-full">
                          New
                        </span>
                      )}
                      <div className="flex items-center gap-1 text-sm text-gray-500">
                        <FiClock size={14} />
                        <span>{formatDate(user.last_message)}</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : (
        // Conversation View (existing code)
        <div className="h-full flex flex-col">
          {/* Header */}
          <div className="p-4 border-b border-gray-200 bg-gray-50">
            <div className="flex items-center gap-3">
              <button
                onClick={handleBackToHistoryUsers}
                className="p-2 hover:bg-gray-200 rounded-lg transition-colors"
              >
                <FiArrowLeft size={20} />
              </button>
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 bg-green-100 rounded-full flex items-center justify-center">
                  <FiUser className="text-green-600" size={16} />
                </div>
                <div>
                  <h2 className="font-semibold text-gray-900">{selectedContact.contact}</h2>
                  <p className="text-sm text-gray-500">
                    Conversation with {selectedReceiver.name}
                  </p>
                </div>
              </div>
            </div>
          </div>

          {/* Messages */}
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {loading ? (
              <div className="text-center py-8">
                <div className="animate-spin rounded-full h-6 w-6 border-b-2 border-blue-600 mx-auto mb-2"></div>
                <p className="text-gray-500">Loading conversation...</p>
              </div>
            ) : conversation.length === 0 ? (
              <div className="text-center py-8">
                <FiMessageCircle className="mx-auto text-gray-400 mb-4" size={48} />
                <p className="text-gray-500">No messages yet.</p>
              </div>
            ) : (
              conversation.map((message) => (
                <div
                  key={message.id}
                  className={`flex ${
                    message.sender === selectedReceiver.email ? 'justify-end' : 'justify-start'
                  }`}
                >
                  <div
                    className={`max-w-xs lg:max-w-md rounded-lg px-4 py-2 ${
                      message.sender === selectedReceiver.email
                        ? 'bg-blue-600 text-white'
                        : 'bg-gray-100 text-gray-900'
                    }`}
                  >
                    <div className="text-xs opacity-75 mb-1">
                      {message.sender === selectedReceiver.email ? 'You' : message.sender}
                    </div>
                    <ReactMarkdown>{message.message}</ReactMarkdown>
                    <p className={`text-xs mt-1 ${
                      message.sender === selectedReceiver.email ? 'opacity-75' : 'text-gray-500'
                    }`}>
                      {formatDate(message.created_at)}
                    </p>
                  </div>
                </div>
              ))
            )}
          </div>

          {/* Error Display */}
          {error && (
            <div className="p-4 bg-red-50 border-t border-red-200">
              <p className="text-red-800 text-sm">{error}</p>
            </div>
          )}

          {/* Message Input */}
          <form onSubmit={handleSendMessage} className="p-4 border-t border-gray-200 bg-white">
            <div className="flex gap-3">
              <input
                type="text"
                value={newMessage}
                onChange={(e) => setNewMessage(e.target.value)}
                placeholder={`Send message to ${selectedContact.contact}...`}
                className="flex-1 px-4 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent outline-none"
                disabled={sending}
              />
              <button
                type="submit"
                disabled={!newMessage.trim() || sending}
                className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors flex items-center gap-2"
              >
                <FiSend size={16} />
                {sending ? "Sending..." : "Send"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* New Message Modal */}
      {showNewMessageModal && (
        <div className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-md mx-4">
            <div className="p-4 border-b border-gray-200 flex items-center justify-between">
              <h3 className="text-lg font-semibold text-gray-900">New Message</h3>
              <button
                onClick={() => setShowNewMessageModal(false)}
                className="p-2 hover:bg-gray-100 rounded-lg transition-colors"
              >
                <FiX size={20} />
              </button>
            </div>
            
            <form onSubmit={handleNewMessage} className="p-4 space-y-4">
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  From: {selectedReceiver?.email}
                </label>
              </div>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  To:
                </label>
                <input
                  type="text"
                  value={newMessageReceiver}
                  onChange={(e) => setNewMessageReceiver(e.target.value)}
                  placeholder="Enter email or contact..."
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent outline-none"
                  required
                />
              </div>
              
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-2">
                  Message:
                </label>
                <textarea
                  value={newMessageContent}
                  onChange={(e) => setNewMessageContent(e.target.value)}
                  placeholder="Type your message..."
                  rows={4}
                  className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-transparent outline-none resize-none"
                  required
                />
              </div>
              
              <div className="flex gap-3 pt-4">
                <button
                  type="button"
                  onClick={() => setShowNewMessageModal(false)}
                  className="flex-1 px-4 py-2 border border-gray-300 text-gray-700 rounded-lg hover:bg-gray-50 transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={sendingNewMessage || !newMessageReceiver.trim() || !newMessageContent.trim()}
                  className="flex-1 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors flex items-center justify-center gap-2"
                >
                  <FiSend size={16} />
                  {sendingNewMessage ? "Sending..." : "Send"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default GmailPage;