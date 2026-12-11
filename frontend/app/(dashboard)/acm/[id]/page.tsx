import { redirect } from 'next/navigation'

export default async function AcmIndex({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  redirect(`/acm/${id}/propiedad`)
}
