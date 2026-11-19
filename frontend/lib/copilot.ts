const API = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000'

/**
 * Un turno del copiloto: manda el mensaje y devuelve la respuesta en texto.
 *
 * La historia vive en el backend (checkpointer por `conversationId`), así que
 * acá sólo viaja el mensaje nuevo.
 */
export async function sendCopilotMessage(conversationId: string, text: string): Promise<string> {
  const res = await fetch(`${API}/api/v1/copilot/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ conversation_id: conversationId, text }),
  })
  if (!res.ok) {
    const detail = await res.json().then((b) => b?.detail).catch(() => null)
    throw new Error(
      typeof detail === 'string' ? detail : `El copiloto no respondió (HTTP ${res.status}).`,
    )
  }
  const body = (await res.json()) as { reply: string }
  return body.reply
}
