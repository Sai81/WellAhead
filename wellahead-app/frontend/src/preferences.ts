import { useState } from 'react'
import { WINDOWS, type Window } from './api'

const KEY = 'wellahead.usualDays'

function stored(): Window {
  try {
    const value = Number(localStorage.getItem(KEY))
    return (WINDOWS as readonly number[]).includes(value) ? value as Window : 14
  } catch {
    return 14 // storage can be unavailable (private mode, some embeds)
  }
}

/**
 * The "Your usual" window (7 or 14 days), shared by the dashboard, Back on track and Look ahead
 * so all three compare against the same usual. Remembered in this browser.
 */
export function useUsualWindow(): [Window, (days: Window) => void] {
  const [days, setDays] = useState<Window>(stored)
  return [days, (next: Window) => {
    setDays(next)
    try { localStorage.setItem(KEY, String(next)) } catch { /* not remembered, still applied */ }
  }]
}
