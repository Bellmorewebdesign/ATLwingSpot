import { CONTACT_ENDPOINT } from '../data/site'
import { SubmitError } from './franchiseSubmit'

/**
 * Posting the contact form to aws/contact-form/.
 *
 * Same shape as the franchising form's submit (franchiseSubmit.js): resolves
 * on success, throws SubmitError otherwise, and keeps its own browser-side
 * cooldown under its own key, so sending one form never makes the other wait.
 * The cooldown is a courtesy only; the real limits are in DynamoDB behind the
 * endpoint.
 */

export const COOLDOWN_SECONDS = 60
const STORE_KEY = 'atlws.contact.lastSubmitAt'
let memoryFallback = 0

function readLastSubmit() {
  try {
    const at = Number(window.localStorage.getItem(STORE_KEY) || 0)
    return Number.isFinite(at) ? at : 0
  } catch {
    return memoryFallback
  }
}

function writeLastSubmit(at) {
  memoryFallback = at
  try {
    window.localStorage.setItem(STORE_KEY, String(at))
  } catch {
    /* memoryFallback already holds it */
  }
}

/** Whole seconds left on the cooldown, 0 when clear. */
export function cooldownRemaining(now = Date.now()) {
  const last = readLastSubmit()
  if (!last) return 0
  if (last > now) {
    writeLastSubmit(0)
    return 0
  }
  const left = Math.ceil((last + COOLDOWN_SECONDS * 1000 - now) / 1000)
  return left > 0 ? left : 0
}

export function startCooldown(now = Date.now()) {
  writeLastSubmit(now)
}

function retryAfterFrom(res, payload) {
  const header = Number(res.headers.get('retry-after'))
  if (Number.isFinite(header) && header > 0) return Math.ceil(header)
  const fromBody = Number(payload && payload.retryAfter)
  if (Number.isFinite(fromBody) && fromBody > 0) return Math.ceil(fromBody)
  return COOLDOWN_SECONDS
}

export async function submitContact(values, { honeypotName, honeypotValue = '' } = {}) {
  const payload = {
    topic: values.topic ?? '',
    name: values.name ?? '',
    email: values.email ?? '',
    phone: values.phone ?? '',
    location: values.location ?? '',
  }
  if (honeypotName) payload[honeypotName] = honeypotValue

  let res
  try {
    res = await fetch(CONTACT_ENDPOINT, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(payload),
    })
  } catch {
    throw new SubmitError(
      'We could not reach the server. Check your connection and try again.',
      { code: 'network' }
    )
  }

  let back = null
  try {
    back = await res.json()
  } catch {
    back = null
  }

  if (res.ok && back && back.ok) return

  if (res.status === 400 && back && back.fields) {
    throw new SubmitError(back.message || 'Please check the highlighted fields.', {
      code: 'validation',
      fields: back.fields,
    })
  }
  if (res.status === 429) {
    throw new SubmitError(
      (back && back.message) || 'Too many requests. Please try again shortly.',
      { code: 'rate_limited', retryAfter: retryAfterFrom(res, back) }
    )
  }
  if (res.status === 503) {
    throw new SubmitError(
      'The form is temporarily unavailable. Please try again in a few minutes.',
      { code: 'unavailable' }
    )
  }
  // 404/403 here means the /contact route is not deployed yet; anything else
  // is a server problem. Neither is something the visitor can fix.
  // Only our own Lambda's replies carry an "error" code; API Gateway's own
  // (e.g. {"message":"Not Found"}) are not fit to show a visitor.
  const ours = back && typeof back.error === 'string'
  throw new SubmitError(
    (ours && back.message) ||
      'Something went wrong sending that. Please try again in a few minutes, or message us on Instagram.',
    { code: (ours && back.error) || 'server_error' }
  )
}
