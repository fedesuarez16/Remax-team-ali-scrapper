'use client'
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { Mic, Square } from 'lucide-react'

// Web Speech API: Chrome y Edge la traen (con prefijo webkit); Firefox no. Los
// tipos no vienen en lib.dom, se declara lo mínimo que se usa.
type Resultado = { isFinal: boolean; 0: { transcript: string } }
type EventoVoz = { resultIndex: number; results: ArrayLike<Resultado> }
type Reconocedor = {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((e: EventoVoz) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
}
type Constructor = new () => Reconocedor

function constructor(): Constructor | null {
  if (typeof window === 'undefined') return null
  const w = window as unknown as { SpeechRecognition?: Constructor; webkitSpeechRecognition?: Constructor }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null
}

const nada = () => () => {}

const ERRORES: Record<string, string> = {
  'not-allowed': 'El navegador no tiene permiso para usar el micrófono.',
  'service-not-allowed': 'El navegador no tiene permiso para usar el micrófono.',
  'audio-capture': 'No encontramos un micrófono.',
  network: 'El dictado necesita conexión a internet.',
}

/** "texto" + "dictado" con un espacio o un punto en el medio, según haga falta. */
export function sumarDictado(actual: string, dictado: string): string {
  const nuevo = dictado.trim()
  if (!nuevo) return actual
  const base = actual.replace(/\s+$/, '')
  if (!base) return nuevo.charAt(0).toUpperCase() + nuevo.slice(1)
  return `${base} ${nuevo}`
}

/**
 * Micrófono para dictar la descripción (es-AR). Cada frase reconocida se
 * agrega al final del texto con `onTexto`, que pasa por el autosave. Si el
 * navegador no tiene reconocimiento de voz, el botón no se muestra.
 */
export function Dictado({ onTexto }: { onTexto: (frase: string) => void }) {
  const soportado = useSyncExternalStore(nada, () => constructor() !== null, () => false)
  const [escuchando, setEscuchando] = useState(false)
  const [parcial, setParcial] = useState('')
  const [error, setError] = useState<string | null>(null)
  const rec = useRef<Reconocedor | null>(null)
  const onTextoRef = useRef(onTexto)
  useEffect(() => {
    onTextoRef.current = onTexto
  }, [onTexto])

  useEffect(() => () => rec.current?.stop(), [])

  if (!soportado) return null

  const empezar = () => {
    const C = constructor()
    if (!C) return
    const r = new C()
    r.lang = 'es-AR'
    r.continuous = true
    r.interimResults = true
    r.onresult = (e) => {
      let provisorio = ''
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i]
        if (res.isFinal) onTextoRef.current(res[0].transcript)
        else provisorio += res[0].transcript
      }
      setParcial(provisorio)
    }
    r.onerror = (e) => {
      if (e.error !== 'no-speech' && e.error !== 'aborted') setError(ERRORES[e.error] ?? 'No pudimos usar el dictado.')
    }
    r.onend = () => {
      setEscuchando(false)
      setParcial('')
    }
    rec.current = r
    setError(null)
    r.start()
    setEscuchando(true)
  }

  return (
    <div className="space-y-1">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => (escuchando ? rec.current?.stop() : empezar())}
          aria-label={escuchando ? 'Dejar de dictar' : 'Dictar la descripción'}
          aria-pressed={escuchando}
          className={`flex size-8 shrink-0 items-center justify-center rounded-full border transition ${
            escuchando
              ? 'animate-pulse border-red-500 bg-red-500 text-white'
              : 'border-border bg-card text-muted-foreground hover:bg-muted hover:text-foreground'
          }`}
        >
          {escuchando ? <Square className="size-3.5" /> : <Mic className="size-4" />}
        </button>
        <span className="text-xs text-muted-foreground">
          {escuchando ? 'Te escuchamos… tocá de nuevo para terminar.' : 'Tocá el micrófono para dictar. Podés editar el texto después.'}
        </span>
      </div>
      {parcial && <p className="pl-10 text-xs italic text-muted-foreground">{parcial}</p>}
      {error && <p className="pl-10 text-xs text-red-600 dark:text-red-400">{error}</p>}
    </div>
  )
}
