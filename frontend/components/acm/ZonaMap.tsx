'use client'
import 'leaflet/dist/leaflet.css'
import { useEffect } from 'react'
import { Circle, CircleMarker, MapContainer, useMap } from 'react-leaflet'
import { BaseTiles } from '@/components/map/BaseTiles'

// Se importa SÓLO con `dynamic({ ssr: false })`: Leaflet toca `window` al evaluarse.

function Encuadre({ lat, lng, radio }: { lat: number; lng: number; radio: number }) {
  const map = useMap()
  useEffect(() => {
    // Un grado de latitud ≈ 111 km: alcanza para encuadrar el círculo con aire.
    const d = (radio * 1.4) / 111_000
    map.fitBounds([[lat - d, lng - d], [lat + d, lng + d]])
  }, [map, lat, lng, radio])
  return null
}

/** Mini mapa de la zona de búsqueda: la propiedad y el radio de comparables. */
export default function ZonaMap({ lat, lng, radio }: { lat: number; lng: number; radio: number }) {
  return (
    <MapContainer
      center={[lat, lng]}
      zoom={15}
      className="h-full w-full"
      scrollWheelZoom={false}
      dragging={false}
      zoomControl={false}
      attributionControl={false}
    >
      <BaseTiles />
      <Encuadre lat={lat} lng={lng} radio={radio} />
      <Circle center={[lat, lng]} radius={radio} pathOptions={{ color: '#111', weight: 1, fillOpacity: 0.08 }} />
      <CircleMarker
        center={[lat, lng]}
        radius={7}
        pathOptions={{ color: '#fff', weight: 2, fillColor: '#111', fillOpacity: 1 }}
      />
    </MapContainer>
  )
}
