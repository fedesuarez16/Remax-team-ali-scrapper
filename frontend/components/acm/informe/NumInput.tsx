'use client'
import { useState } from 'react'

/** "1,05" y "1.05" → 1.05; "185.000" y "185.000,5" → miles con punto. */
export function parsear(t: string): number {
  if (t.includes(',')) return Number(t.replace(/\./g, '').replace(',', '.'))
  if (/^-?\d{1,3}(\.\d{3})+$/.test(t)) return Number(t.replace(/\./g, ''))
  return Number(t)
}

/**
 * Input numérico que acepta coma decimal ("1,05") y vacío (= sin dato).
 * `escala` convierte lo que se ve en lo que se guarda: 100 para porcentajes
 * (se tipea 10, se guarda 0,10).
 */
export function NumInput({
  valor, onCambio, escala = 1, placeholder, className = '', sufijo,
}: {
  valor: number | null | undefined
  onCambio: (n: number | null) => void
  escala?: number
  placeholder?: string
  className?: string
  sufijo?: string
}) {
  const mostrar = (v: number | null | undefined) =>
    v == null ? '' : String(Math.round(v * escala * 10000) / 10000).replace('.', ',')
  const [texto, setTexto] = useState(mostrar(valor))
  const [enFoco, setEnFoco] = useState(false)
  const visible = enFoco ? texto : mostrar(valor)

  return (
    <div className="relative">
      <input
        inputMode="decimal"
        value={visible}
        placeholder={placeholder}
        onFocus={() => {
          setTexto(mostrar(valor))
          setEnFoco(true)
        }}
        onBlur={() => setEnFoco(false)}
        onChange={(e) => {
          const t = e.target.value.replace(/[^\d.,-]/g, '')
          setTexto(t)
          if (t.trim() === '') return onCambio(null)
          const n = parsear(t)
          if (Number.isFinite(n)) onCambio(n / escala)
        }}
        className={`w-full rounded-md border border-border bg-background px-2 py-1 text-right text-sm tabular-nums outline-none focus:ring-2 focus:ring-ring ${sufijo ? 'pr-6' : ''} ${className}`}
      />
      {sufijo && <span className="pointer-events-none absolute right-2 top-1.5 text-xs text-muted-foreground">{sufijo}</span>}
    </div>
  )
}
