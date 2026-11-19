'use client'
import dynamic from 'next/dynamic'

// Sólo en el cliente: la conversación se restaura desde localStorage al montar,
// y eso no existe en el render del servidor.
const CopilotChat = dynamic(() => import('@/components/copilot/CopilotChat'), { ssr: false })

export default function CopilotoPage() {
  return <CopilotChat />
}
