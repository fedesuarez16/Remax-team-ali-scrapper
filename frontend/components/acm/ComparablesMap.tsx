'use client'
import 'leaflet/dist/leaflet.css'
import { useEffect, useState } from 'react'
import L from 'leaflet'
import { Circle, CircleMarker, MapContainer, Marker, Polygon, Polyline, useMap, useMapEvents } from 'react-leaflet'
import { BaseTiles } from '@/components/map/BaseTiles'
import { precioCorto, type Comparable } from '@/lib/acm'

// Se importa SÓLO con `dynamic({ ssr: false })`: Leaflet toca `window` al evaluarse.

const CELDA = 56 // px: dos avisos más cerca que esto en pantalla se agrupan

type Grupo = { lat: number; lng: number; items: Comparable[] }

function html(clase: string, texto: string) {
  return L.divIcon({ className: '', html: `<div class="${clase}">${texto}</div>`, iconSize: undefined })
}

const PILL = 'whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold shadow -translate-x-1/2 -translate-y-1/2 inline-block'

function Encuadre({ lat, lng, radio, zona }: { lat: number; lng: number; radio: number; zona: [number, number][] | null }) {
  const map = useMap()
  const clave = JSON.stringify(zona)
  useEffect(() => {
    if (zona && zona.length >= 3) {
      map.fitBounds(L.latLngBounds(zona).pad(0.15))
      return
    }
    const d = (radio * 1.15) / 111_000
    map.fitBounds([[lat - d, lng - d], [lat + d, lng + d]])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, lat, lng, radio, clave])
  return null
}

/** En modo dibujo, cada clic en el mapa suma un vértice. */
function Dibujo({ puntos, onPunto }: { puntos: [number, number][]; onPunto: (p: [number, number]) => void }) {
  useMapEvents({ click: (e) => onPunto([e.latlng.lat, e.latlng.lng]) })
  return (
    <>
      {puntos.length >= 3
        ? <Polygon positions={puntos} pathOptions={{ color: '#2563eb', weight: 2, dashArray: '6 4', fillOpacity: 0.1 }} />
        : <Polyline positions={puntos} pathOptions={{ color: '#2563eb', weight: 2, dashArray: '6 4' }} />}
      {puntos.map((p, i) => (
        <CircleMarker key={i} center={p} radius={5} pathOptions={{ color: '#fff', weight: 2, fillColor: '#2563eb', fillOpacity: 1 }} />
      ))}
    </>
  )
}

function Marcadores({ comparables, onElegirTarjeta }: { comparables: Comparable[]; onElegirTarjeta: (id: string) => void }) {
  const map = useMap()
  const [vista, setVista] = useState(0)
  useMapEvents({ zoomend: () => setVista((v) => v + 1), moveend: () => setVista((v) => v + 1) })

  const conUbicacion = comparables.filter((c) => c.lat != null && c.lng != null)
  // Las elegidas van siempre sueltas (verdes, con su número); el resto se agrupa.
  const sueltas = conUbicacion.filter((c) => c.elegida)
  const grupos = new Map<string, Grupo>()
  void vista
  for (const c of conUbicacion.filter((c) => !c.elegida)) {
    const p = map.latLngToContainerPoint([c.lat!, c.lng!])
    const k = `${Math.floor(p.x / CELDA)}:${Math.floor(p.y / CELDA)}`
    const g = grupos.get(k)
    if (g) g.items.push(c)
    else grupos.set(k, { lat: c.lat!, lng: c.lng!, items: [c] })
  }

  return (
    <>
      {[...grupos.entries()].map(([k, g]) =>
        g.items.length === 1 ? (
          <Marker
            key={g.items[0].id}
            position={[g.lat, g.lng]}
            icon={html(`${PILL} bg-white text-black border border-black/10`, precioCorto(g.items[0].precio, g.items[0].moneda))}
            eventHandlers={{ click: () => onElegirTarjeta(g.items[0].id) }}
          />
        ) : (
          <Marker
            key={`g${k}`}
            position={[
              g.items.reduce((s, c) => s + c.lat!, 0) / g.items.length,
              g.items.reduce((s, c) => s + c.lng!, 0) / g.items.length,
            ]}
            icon={html(`${PILL} bg-black text-white`, `${g.items.length} props`)}
            eventHandlers={{
              click: () => map.fitBounds(L.latLngBounds(g.items.map((c) => [c.lat!, c.lng!] as [number, number])).pad(0.3)),
            }}
          />
        ),
      )}
      {sueltas.map((c) => (
        <Marker
          key={c.id}
          position={[c.lat!, c.lng!]}
          zIndexOffset={1000}
          icon={html(`${PILL} bg-emerald-600 text-white`, `${c.numero} · ${precioCorto(c.precio, c.moneda)}`)}
          eventHandlers={{ click: () => onElegirTarjeta(c.id) }}
        />
      ))}
    </>
  )
}

/** Mapa de comparables: tu propiedad, el radio y los avisos (agrupados si se pisan). */
export default function ComparablesMap({
  lat, lng, radio, zona, dibujo, onPunto, comparables, onElegirTarjeta,
}: {
  lat: number
  lng: number
  radio: number
  /** Zona guardada: si hay, reemplaza al círculo del radio. */
  zona: [number, number][] | null
  /** Vértices mientras se dibuja; null = no se está dibujando. */
  dibujo: [number, number][] | null
  onPunto: (p: [number, number]) => void
  comparables: Comparable[]
  onElegirTarjeta: (id: string) => void
}) {
  return (
    <MapContainer
      center={[lat, lng]}
      zoom={15}
      className={`h-full w-full ${dibujo ? 'cursor-crosshair' : ''}`}
      attributionControl={false}
      doubleClickZoom={!dibujo}
    >
      <BaseTiles />
      <Encuadre lat={lat} lng={lng} radio={radio} zona={zona} />
      {zona && zona.length >= 3 && !dibujo ? (
        <Polygon positions={zona} pathOptions={{ color: '#111', weight: 1.5, fillOpacity: 0.06 }} />
      ) : !dibujo ? (
        <Circle center={[lat, lng]} radius={radio} pathOptions={{ color: '#111', weight: 1, fillOpacity: 0.06 }} />
      ) : null}
      {dibujo && <Dibujo puntos={dibujo} onPunto={onPunto} />}
      <Marker
        position={[lat, lng]}
        zIndexOffset={2000}
        icon={html(`${PILL} bg-red-600 text-white`, 'Tu propiedad')}
      />
      <Marcadores comparables={comparables} onElegirTarjeta={onElegirTarjeta} />
    </MapContainer>
  )
}
