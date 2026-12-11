import { AcmShell } from '@/components/acm/AcmShell'

export default async function AcmLayout({
  children,
  params,
}: {
  children: React.ReactNode
  params: Promise<{ id: string }>
}) {
  const { id } = await params
  return <AcmShell id={id}>{children}</AcmShell>
}
