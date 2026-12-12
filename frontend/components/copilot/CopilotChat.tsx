'use client'
import { Fragment, useEffect, useRef, useState } from 'react'
import { ArrowUp, Bot, RotateCcw, Sparkles } from 'lucide-react'
import { useCopilot, type CopilotMessage } from '@/hooks/useCopilot'
import { cn } from '@/lib/utils'

// Links absolutos y las rutas del ACM ("/acm/<id>"), que el backend manda
// relativas cuando no tiene FRONTEND_URL configurado.
const URL_RE = /(https?:\/\/[^\s)]+|(?<![\w/])\/acm\/[\w-]+)/g

/** Texto con los links clickeables; el resto se respeta tal cual (saltos incluidos). */
function Linkified({ text }: { text: string }) {
  const parts = text.split(URL_RE)
  return (
    <>
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <a
            key={i}
            href={part}
            target="_blank"
            rel="noopener noreferrer"
            className="break-all underline underline-offset-2 hover:opacity-80"
          >
            {part}
          </a>
        ) : (
          <Fragment key={i}>{part}</Fragment>
        ),
      )}
    </>
  )
}

function AssistantAvatar() {
  return (
    <div className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-foreground">
      <Sparkles className="size-3.5 text-background" />
    </div>
  )
}

function Bubble({ message }: { message: CopilotMessage }) {
  if (message.role === 'user') {
    return (
      <div className="flex justify-end">
        <div className="max-w-[75%] whitespace-pre-wrap rounded-2xl rounded-tr-sm bg-foreground px-4 py-2.5 text-sm text-background">
          {message.text}
        </div>
      </div>
    )
  }
  return (
    <div className="flex items-start gap-3">
      <AssistantAvatar />
      <div
        className={cn(
          'max-w-[75%] whitespace-pre-wrap rounded-2xl rounded-tl-sm px-4 py-2.5 text-sm ring-1',
          message.role === 'error'
            ? 'bg-destructive/10 text-destructive ring-destructive/30'
            : 'bg-card text-foreground ring-border',
        )}
      >
        <Linkified text={message.text} />
      </div>
    </div>
  )
}

const SUGERENCIAS = [
  'Buscame casas en venta en City Bell hasta USD 150.000',
  '¿Cómo va mi última búsqueda?',
  'Mostrame las 5 mejores con 3 ambientes o más',
]

export default function CopilotChat() {
  const { messages, isSending, send, reset } = useCopilot()
  const [input, setInput] = useState('')
  const bottomRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const canSubmit = !isSending && input.trim().length > 0

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isSending])

  function submit(text: string = input) {
    if (isSending || !text.trim()) return
    setInput('')
    if (textareaRef.current) textareaRef.current.style.height = 'auto'
    void send(text)
  }

  function handleInput(e: React.ChangeEvent<HTMLTextAreaElement>) {
    setInput(e.target.value)
    e.target.style.height = 'auto'
    e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`
  }

  return (
    <div className="flex h-full flex-col bg-background text-foreground">
      <header className="flex items-center gap-3 border-b border-border px-6 py-4">
        <div className="flex size-8 items-center justify-center rounded-lg bg-foreground">
          <Bot className="size-4 text-background" />
        </div>
        <div>
          <h1 className="text-sm font-semibold text-foreground">Copiloto</h1>
          <p className="text-xs text-muted-foreground">
            Lanzá búsquedas y consultá resultados conversando
          </p>
        </div>
        <button
          onClick={reset}
          disabled={isSending || messages.length === 0}
          className="ml-auto flex items-center gap-1.5 rounded-full bg-muted px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-muted/70 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <RotateCcw className="size-3.5" />
          Nueva conversación
        </button>
      </header>

      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-6 px-4 py-6">
          {messages.length === 0 && (
            <div className="flex flex-col items-center gap-4 pt-16 text-center">
              <div className="flex size-14 items-center justify-center rounded-2xl bg-muted ring-1 ring-border">
                <Bot className="size-6 text-foreground" />
              </div>
              <div>
                <p className="text-base font-semibold">¿En qué te ayudo?</p>
                <p className="mt-1 text-sm text-muted-foreground">
                  Pedime una búsqueda, preguntame cómo va o pedime los mejores resultados.
                </p>
              </div>
              <div className="flex flex-wrap justify-center gap-2">
                {SUGERENCIAS.map((s) => (
                  <button
                    key={s}
                    onClick={() => submit(s)}
                    disabled={isSending}
                    className="rounded-full px-3 py-1.5 text-xs text-foreground ring-1 ring-border transition hover:bg-muted disabled:opacity-50"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((m) => <Bubble key={m.id} message={m} />)}

          {isSending && (
            <div className="flex items-start gap-3">
              <AssistantAvatar />
              <div className="flex items-center gap-1 rounded-2xl rounded-tl-sm bg-card px-4 py-3.5 ring-1 ring-border">
                {[0, 150, 300].map((delay) => (
                  <span
                    key={delay}
                    className="size-1.5 animate-bounce rounded-full bg-muted-foreground"
                    style={{ animationDelay: `${delay}ms` }}
                  />
                ))}
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      <div className="border-t border-border p-4">
        <div className="mx-auto flex w-full max-w-3xl items-end gap-2 rounded-2xl bg-card px-4 py-3 ring-1 ring-border focus-within:ring-foreground/30">
          <textarea
            ref={textareaRef}
            value={input}
            onChange={handleInput}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                submit()
              }
            }}
            placeholder={isSending ? 'El copiloto está respondiendo...' : 'Escribile al copiloto...'}
            rows={1}
            disabled={isSending}
            className="flex-1 resize-none bg-transparent text-sm text-foreground placeholder:text-muted-foreground focus:outline-none disabled:cursor-not-allowed"
            style={{ height: 'auto', minHeight: '24px' }}
          />
          <button
            onClick={() => submit()}
            disabled={!canSubmit}
            aria-label="Enviar"
            className={cn(
              'flex size-8 shrink-0 items-center justify-center rounded-xl transition-all',
              canSubmit
                ? 'bg-foreground text-background hover:bg-foreground/85'
                : 'cursor-not-allowed bg-muted text-muted-foreground',
            )}
          >
            <ArrowUp className="size-4" />
          </button>
        </div>
        <p className="mt-2 text-center text-xs text-muted-foreground">
          Las búsquedas tardan unos minutos: lanzala y después preguntá cómo va.
        </p>
      </div>
    </div>
  )
}
