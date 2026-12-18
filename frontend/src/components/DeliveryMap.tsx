/*
 * Live delivery map (Leaflet + OpenStreetMap tiles).
 *
 * Draws every delivery's pickup, dropoff, the straight line between them (dashed: it is not the
 * road route), the driver's trail and current position, plus optional driver markers and a draft
 * route while a shipment is being set up. Labels are built as text nodes, never HTML strings, so
 * names from supplier or driver data cannot inject markup.
 */
import { useEffect, useRef } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { Delivery, FleetDriver, GeoPoint } from '../api/types'

const COLORS = {
  PENDING: '#64748b',
  IN_TRANSIT: '#0d9488',
  STALLED: '#dc2626',
  ARRIVED: '#16a34a',
  driver: '#f59e0b',
  draft: '#7c3aed',
} as const

const INDIA_CENTER: L.LatLngTuple = [20.6, 78.9]

function textEl(lines: string[]): HTMLElement {
  const el = document.createElement('div')
  lines.forEach((line, i) => {
    const row = document.createElement(i === 0 ? 'strong' : 'div')
    row.textContent = line
    el.appendChild(row)
  })
  return el
}

function pin(className: string): L.DivIcon {
  return L.divIcon({ className: '', html: `<span class="map-pin ${className}"></span>`, iconSize: [22, 22], iconAnchor: [11, 11] })
}

function deliveryPoints(d: Delivery): L.LatLngTuple[] {
  const t = d.tracking
  const pts: L.LatLngTuple[] = [
    [t.origin.latitude, t.origin.longitude],
    [t.destination.latitude, t.destination.longitude],
  ]
  if (t.current_position) pts.push([t.current_position.latitude, t.current_position.longitude])
  return pts
}

export interface DeliveryMapProps {
  deliveries: Delivery[]
  drivers?: FleetDriver[]
  selectedId: number | null
  onSelect?: (poId: number) => void
  /** Route being set up for a new shipment */
  draft?: { origin?: GeoPoint | null; destination?: GeoPoint | null }
  /** When set, the next map click reports a point through onPick */
  pickMode?: 'origin' | 'destination' | null
  onPick?: (point: GeoPoint) => void
  /** Pan to this point (e.g. a driver chosen in the list) */
  focus?: GeoPoint | null
}

export function DeliveryMap({
  deliveries,
  drivers = [],
  selectedId,
  onSelect,
  draft,
  pickMode = null,
  onPick,
  focus,
}: DeliveryMapProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<L.Map | null>(null)
  const layersRef = useRef<L.LayerGroup | null>(null)
  const fittedAllRef = useRef(false)
  // Latest callbacks for the map's own event handlers
  const pickRef = useRef({ pickMode, onPick })
  pickRef.current = { pickMode, onPick }

  // Create the map once
  useEffect(() => {
    if (!containerRef.current || mapRef.current) return
    const map = L.map(containerRef.current, { zoomControl: true, worldCopyJump: true }).setView(INDIA_CENTER, 5)
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map)
    layersRef.current = L.layerGroup().addTo(map)
    map.on('click', (e: L.LeafletMouseEvent) => {
      const { pickMode: mode, onPick: report } = pickRef.current
      if (mode && report) report({ latitude: +e.latlng.lat.toFixed(6), longitude: +e.latlng.lng.toFixed(6) })
    })
    mapRef.current = map
    // The container may still be sizing when the map is created
    const t = window.setTimeout(() => map.invalidateSize(), 50)
    return () => {
      window.clearTimeout(t)
      map.remove()
      mapRef.current = null
      layersRef.current = null
    }
  }, [])

  // Redraw deliveries, drivers and the draft route
  useEffect(() => {
    const group = layersRef.current
    if (!group) return
    group.clearLayers()

    deliveries.forEach((d) => {
      const t = d.tracking
      const selected = d.purchase_order_id === selectedId
      const color = COLORS[t.status] ?? COLORS.PENDING
      // While a point is being picked, a click on a route or pin sets that point instead of
      // selecting the delivery (Leaflet does not pass clicks on layers through to the map)
      const select = (e: L.LeafletMouseEvent) => {
        const { pickMode: mode, onPick: report } = pickRef.current
        if (mode && report) {
          L.DomEvent.stopPropagation(e)
          report({ latitude: +e.latlng.lat.toFixed(6), longitude: +e.latlng.lng.toFixed(6) })
          return
        }
        onSelect?.(d.purchase_order_id)
      }
      const from: L.LatLngTuple = [t.origin.latitude, t.origin.longitude]
      const to: L.LatLngTuple = [t.destination.latitude, t.destination.longitude]

      L.polyline([from, to], {
        color,
        weight: selected ? 3 : 2,
        opacity: selected ? 0.8 : 0.45,
        dashArray: '6 8',
      })
        .bindTooltip(textEl([d.po_number, 'Straight line between pickup and dropoff']), { sticky: true })
        .on('click', select)
        .addTo(group)

      if (t.path.length > 1) {
        L.polyline(t.path.map((p) => [p.latitude, p.longitude] as L.LatLngTuple), {
          color,
          weight: selected ? 5 : 3,
          opacity: 0.9,
        }).on('click', select).addTo(group)
      }

      L.marker(from, { icon: pin('pin-pickup') })
        .bindTooltip(textEl(['Pickup', t.origin.name ?? d.supplier_name ?? '']))
        .on('click', select)
        .addTo(group)
      L.marker(to, { icon: pin('pin-dropoff') })
        .bindTooltip(textEl(['Dropoff', t.destination.name ?? '']))
        .on('click', select)
        .addTo(group)

      if (t.current_position && t.status !== 'ARRIVED') {
        L.marker([t.current_position.latitude, t.current_position.longitude], {
          icon: pin(`pin-vehicle ${t.status === 'STALLED' ? 'stalled' : ''} ${selected ? 'selected' : ''}`),
          zIndexOffset: 1000,
        })
          .bindTooltip(
            textEl([
              d.po_number,
              d.driver?.name ? `Driver: ${d.driver.name}` : 'Driver position',
              `${t.progress_pct.toFixed(0)}% · ${t.remaining_distance_km.toFixed(1)} km left`,
            ]),
          )
          .on('click', select)
          .addTo(group)
      }
    })

    drivers.forEach((drv) => {
      if (!drv.location) return
      L.circleMarker([drv.location.latitude, drv.location.longitude], {
        radius: 7,
        color: '#ffffff',
        weight: 2,
        fillColor: drv.online ? COLORS.driver : '#94a3b8',
        fillOpacity: 1,
      })
        .bindTooltip(textEl([drv.name ?? drv.id, drv.online ? 'Online' : 'Offline']))
        .addTo(group)
    })

    if (draft?.origin) {
      L.marker([draft.origin.latitude, draft.origin.longitude], { icon: pin('pin-pickup draft') })
        .bindTooltip(textEl(['New pickup']))
        .addTo(group)
    }
    if (draft?.destination) {
      L.marker([draft.destination.latitude, draft.destination.longitude], { icon: pin('pin-dropoff draft') })
        .bindTooltip(textEl(['New dropoff']))
        .addTo(group)
    }
    if (draft?.origin && draft?.destination) {
      L.polyline(
        [
          [draft.origin.latitude, draft.origin.longitude],
          [draft.destination.latitude, draft.destination.longitude],
        ],
        { color: COLORS.draft, weight: 2, dashArray: '4 6' },
      ).addTo(group)
    }
  }, [deliveries, drivers, selectedId, draft, onSelect])

  // Frame everything once on first data, then follow the selection. Measured on the next frame:
  // fitting a map whose container is still laying out picks the wrong zoom.
  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    const frame = window.requestAnimationFrame(() => {
      map.invalidateSize()
      const selected = deliveries.find((d) => d.purchase_order_id === selectedId)
      if (selected) {
        map.fitBounds(L.latLngBounds(deliveryPoints(selected)), { padding: [40, 40], maxZoom: 14 })
      } else if (!fittedAllRef.current && deliveries.length > 0) {
        map.fitBounds(L.latLngBounds(deliveries.flatMap(deliveryPoints)), { padding: [40, 40], maxZoom: 12 })
        fittedAllRef.current = true
      }
    })
    return () => window.cancelAnimationFrame(frame)
    // Only re-frame when the selection changes or data first arrives
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId, deliveries.length > 0])

  useEffect(() => {
    if (focus && mapRef.current) mapRef.current.flyTo([focus.latitude, focus.longitude], 14, { duration: 0.6 })
  }, [focus])

  return (
    <div
      ref={containerRef}
      className={`delivery-map ${pickMode ? 'picking' : ''}`}
      role="region"
      aria-label="Delivery map"
    />
  )
}
