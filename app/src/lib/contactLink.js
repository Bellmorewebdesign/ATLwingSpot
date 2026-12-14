import { PAGES } from '../data/routes'

// Links into the contact form with the topic (and, for a shop, the shop)
// already picked, e.g. /contact/?topic=catering&shop=nutley-nj.
//
// The Contact page reads these after it mounts and only preselects; nothing is
// sent and anything preselected can still be changed. Unknown values are
// ignored, so an old or hand-typed link just opens the plain form.
export const CONTACT_TOPICS = {
  general: 'General',
  catering: 'Catering',
  franchise: 'Franchise',
  location: 'A location',
}

export function contactHref({ topic, shop } = {}) {
  const q = new URLSearchParams()
  if (topic && CONTACT_TOPICS[topic]) q.set('topic', topic)
  if (shop) q.set('shop', shop)
  const s = q.toString()
  return PAGES.contact.path + (s ? `?${s}` : '')
}
