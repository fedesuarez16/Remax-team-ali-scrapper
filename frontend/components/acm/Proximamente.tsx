import { Construction } from 'lucide-react'

/** Pestaña del ACM que todavía no está hecha. */
export function Proximamente({ texto }: { texto: string }) {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
      <Construction className="size-10 text-muted-foreground/40" />
      <div>
        <p className="text-sm font-medium">Todavía no está disponible</p>
        <p className="mt-1 max-w-sm text-xs text-muted-foreground">{texto}</p>
      </div>
    </div>
  )
}
