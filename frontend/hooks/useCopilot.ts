'use client'
import { useCallback, useEffect, useState } from 'react'
import { sendCopilotMessage } from '@/lib/copilot'

export type CopilotMessage = {
  id: string
  role: 'user' | 'assistant' | 'error'
  text: string
}

type Stored = { conversationId: string; messages: CopilotMessage[] }

const STORAGE_KEY = 'copilot_conversation'

function newId(): string {
  return crypto.randomUUID()
}

function load(): Stored | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Stored
    return parsed?.conversationId && Array.isArray(parsed.messages) ? parsed : null
  } catch {
    return null
  }
}

function save(value: Stored): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(value))
  } catch {
    // Sin storage (modo privado) la conversación sigue andando; sólo no
    // sobrevive a recargar la página.
  }
}

/**
 * Estado del chat del copiloto.
 *
 * El backend recuerda la conversación por `conversationId`; el navegador sólo
 * guarda la copia para volver a dibujarla al recargar. "Nueva conversación"
 * cambia el id, y con eso el backend arranca un hilo limpio.
 */
export function useCopilot() {
  // Inicialización perezosa desde localStorage: el hook sólo se usa en
  // componentes cargados con `ssr: false`, así que `window` siempre existe.
  const [initial] = useState<Stored>(() => load() ?? { conversationId: newId(), messages: [] })
  const [conversationId, setConversationId] = useState(initial.conversationId)
  const [messages, setMessages] = useState<CopilotMessage[]>(initial.messages)
  const [isSending, setIsSending] = useState(false)

  useEffect(() => {
    save({ conversationId, messages })
  }, [conversationId, messages])

  const send = useCallback(async (text: string) => {
    const trimmed = text.trim()
    if (!trimmed || isSending) return
    setMessages((prev) => [...prev, { id: newId(), role: 'user', text: trimmed }])
    setIsSending(true)
    try {
      const reply = await sendCopilotMessage(conversationId, trimmed)
      setMessages((prev) => [...prev, { id: newId(), role: 'assistant', text: reply }])
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Error desconocido.'
      setMessages((prev) => [...prev, { id: newId(), role: 'error', text: message }])
    } finally {
      setIsSending(false)
    }
  }, [conversationId, isSending])

  const reset = useCallback(() => {
    setConversationId(newId())
    setMessages([])
  }, [])

  return { messages, isSending, send, reset }
}
