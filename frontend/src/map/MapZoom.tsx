import { useEffect } from 'react'
import L from 'leaflet'
import { useMap } from 'react-leaflet'

export function MapZoom() {
  const map = useMap()

  useEffect(() => {
    const container = map.getContainer()
    let targetZoom = map.getZoom()
    let pending = 0
    let pointer = L.point(0, 0)
    let wheelTimer = 0
    let dragging = false

    const finishZoom = () => {
      targetZoom = map.getZoom()
    }
    const applyWheel = () => {
      targetZoom = Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), targetZoom + pending / (map.options.wheelPxPerZoomLevel ?? 240)))
      pending = 0
      const snap = map.options.zoomSnap ?? 0.1
      const zoom = Math.round(targetZoom / snap) * snap
      if (zoom === map.getZoom()) {
        return
      }
      const anchor = map.containerPointToLatLng(pointer)
      const half = map.getSize().divideBy(2)
      const center = map.unproject(map.project(anchor, zoom).subtract(pointer.subtract(half)), zoom)
      map.flyTo(center, zoom, { duration: 0.2, animate: !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches })
    }
    const onWheel = (event: WheelEvent) => {
      const delta = L.DomEvent.getWheelDelta(event)
      if (!delta) {
        return
      }
      event.preventDefault()
      event.stopPropagation()
      if (dragging) {
        return
      }
      pending += delta
      pointer = map.mouseEventToContainerPoint(event)
      clearTimeout(wheelTimer)
      wheelTimer = window.setTimeout(applyWheel, map.options.wheelDebounceTime)
    }

    map.scrollWheelZoom.disable()
    container.addEventListener('wheel', onWheel, { passive: false })
    const pauseWheel = () => { dragging = true }
    const resumeWheel = () => { dragging = false }
    map.on('zoomend', finishZoom)
    map.on('dragstart', pauseWheel)
    map.on('dragend', resumeWheel)

    return () => {
      clearTimeout(wheelTimer)
      container.removeEventListener('wheel', onWheel)
      map.off('zoomend', finishZoom)
      map.off('dragstart', pauseWheel)
      map.off('dragend', resumeWheel)
      map.scrollWheelZoom.enable()
    }
  }, [map])

  return null
}
