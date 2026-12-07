import { useEffect, useRef, useState } from 'react'
import type { LiveMessage } from './types'

/** Auto-reconnecting WebSocket. `path` like "/ws/live"; null disables the socket. */
export function useLiveSocket(path: string | null, onMessage: (m: LiveMessage) => void): boolean {
  const handler = useRef(onMessage)
  handler.current = onMessage
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    if (!path) return
    let ws: WebSocket | null = null
    let closed = false
    let retry = 500
    let timer: ReturnType<typeof setTimeout> | undefined
    let ping: ReturnType<typeof setInterval> | undefined

    const connect = () => {
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
      ws = new WebSocket(`${proto}://${window.location.host}${path}`)
      ws.onopen = () => {
        retry = 500
        setConnected(true)
        ping = setInterval(() => ws?.readyState === WebSocket.OPEN && ws.send('ping'), 25000)
      }
      ws.onmessage = (ev) => {
        try {
          handler.current(JSON.parse(ev.data) as LiveMessage)
        } catch {
          /* ignore malformed */
        }
      }
      ws.onclose = () => {
        setConnected(false)
        if (ping) clearInterval(ping)
        if (!closed) {
          timer = setTimeout(connect, retry)
          retry = Math.min(retry * 2, 5000)
        }
      }
      ws.onerror = () => ws?.close()
    }
    connect()
    return () => {
      closed = true
      if (timer) clearTimeout(timer)
      if (ping) clearInterval(ping)
      ws?.close()
    }
  }, [path])

  return connected
}
