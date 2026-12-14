import { useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { SOCIAL, BRAND, ORDER_URL, ORDER_LABEL } from '../data/site'
import { LOCATIONS, findLocationBySlug } from '../data/locations'
import { Seo } from '../components/Seo'
import { PAGES } from '../data/routes'
import { contactPageData } from '../data/structuredData'
import { InquiryForm } from '../components/InquiryForm'
import { JumpButton } from '../components/JumpButton'
import { submitContact, cooldownRemaining, startCooldown } from '../lib/contactSubmit'
import { CONTACT_TOPICS, contactHref } from '../lib/contactLink'
import { Instagram, TikTok, ArrowUpRight, ArrowRight } from '../components/Icons'
import './Contact.css'

const shopLabel = (l) => `${l.name}, ${l.city}, ${l.state}`

const FIELDS = [
  {
    name: 'topic', label: 'What’s it about', type: 'segmented', full: true, required: true,
    options: ['General', 'Catering', 'Franchise', 'A location'], default: 'General',
  },
  { name: 'name', label: 'Name', type: 'text', required: true, autoComplete: 'name' },
  { name: 'email', label: 'Email', type: 'email', required: true, autoComplete: 'email' },
  { name: 'phone', label: 'Phone', type: 'tel', autoComplete: 'tel' },
  {
    name: 'location', label: 'Which shop', type: 'select',
    options: LOCATIONS.map(shopLabel),
    placeholder: 'Pick a location',
  },
]

// Shown on the page and written into its FAQ structured data, word for word.
// `a` is plain text for search engines; `more` is the on-page link after it.
// Only say what the rest of the site already backs up.
const FAQS = [
  {
    q: 'How do I order ATL Wing Spot?',
    a: 'Order online for pickup or delivery with the Order Now button, or walk in to any of our shops.',
    more: { href: ORDER_URL, label: ORDER_LABEL, external: true },
  },
  {
    q: 'How do I book catering?',
    a: 'Catering goes through the shop that will be cooking it. Find the shop closest to your event and give them a call, or send us a catering question with this form.',
    more: { to: PAGES.bookCatering.path, label: 'Book catering' },
  },
  {
    q: 'Where are ATL Wing Spot locations?',
    a: `We have ${LOCATIONS.length} shops across New York, New Jersey, Pennsylvania, Texas and California, each with its own address, phone number and hours on our locations page.`,
    more: { to: PAGES.locations.path, label: 'All locations' },
  },
  {
    q: 'Are ATL Wing Spot wings halal?',
    a: 'Yes. Our wings are 100% halal, fresh and never frozen, fried to order and tossed in 25+ sauces and dry rubs.',
    more: { to: PAGES.flavors.path, label: 'See the flavors' },
  },
  {
    q: 'How do I open an ATL Wing Spot franchise?',
    a: 'Send an enquiry through the form on our franchise page and our franchise team will follow up by email.',
    more: { to: PAGES.franchise.path, label: 'Franchise opportunities' },
  },
]

const QUICK = [
  { topic: 'catering', label: 'Catering question' },
  { topic: 'location', label: 'About a shop' },
  { topic: 'general', label: 'Feedback' },
]

export default function Contact() {
  const [params] = useSearchParams()
  const topicParam = params.get('topic')
  const shopParam = params.get('shop')

  // From links such as /contact/?topic=catering or ?shop=nutley-nj.
  const prefill = useMemo(() => {
    const shop = shopParam && findLocationBySlug(shopParam)
    const topic = CONTACT_TOPICS[topicParam] || (shop ? CONTACT_TOPICS.location : null)
    if (!topic && !shop) return null
    return { ...(topic && { topic }), ...(shop && { location: shopLabel(shop) }) }
  }, [topicParam, shopParam])

  // The prerendered page has no query string, so anything that depends on it
  // is only shown after mount; otherwise hydration would not match.
  const [mounted, setMounted] = useState(false)
  useEffect(() => setMounted(true), [])
  const activeTopic = mounted ? prefill?.topic : null

  return (
    <div className="page contact ch-cream">
      <Seo page={PAGES.contact} data={contactPageData(FAQS)} />

      <div className="wrap contact__grid">
        <div className="contact__side">
          <h1 className="dsp dsp-md contact__h1">
            <span className="kicker contact__eyebrow">Contact ATL Wing Spot</span>{' '}
            Say<br />something.
          </h1>
          <p className="contact__sub">
            Catering, an order, one of our shops, or the wings were good and you want us to
            know. Send a note and we will get back to you by email.
          </p>

          <div className="contact__quick" role="group" aria-label="Pick a topic">
            {QUICK.map((t) => (
              <Link
                key={t.topic}
                className={`contact__chip ${activeTopic === CONTACT_TOPICS[t.topic] ? 'on' : ''}`}
                to={contactHref({ topic: t.topic })}
                replace
              >
                {t.label}
              </Link>
            ))}
            <Link className="contact__chip" to={PAGES.franchise.path}>Franchise enquiry</Link>
          </div>

          <a className="btn btn-orange contact__order" href={ORDER_URL} target="_blank" rel="noopener noreferrer">
            Hungry now? {ORDER_LABEL} <ArrowRight />
          </a>

          <div className="contact__links">
            <a className="contact__link" href={SOCIAL.instagram} target="_blank" rel="noopener noreferrer">
              <Instagram size={19} /> <span>Instagram</span> <ArrowUpRight size={13} />
            </a>
            <a className="contact__link" href={SOCIAL.tiktok} target="_blank" rel="noopener noreferrer">
              <TikTok size={19} /> <span>TikTok</span> <ArrowUpRight size={13} />
            </a>
          </div>
          <p className="contact__handle">{BRAND.handle}</p>
          <p className="contact__alt">
            Looking for a shop? <Link to="/locations/" className="tlink">All locations</Link>
          </p>
        </div>

        <div className="contact__card" id="contact-form">
          {/* Posts to a Lambda behind the same API as the franchising form,
              which validates it, rate limits it and emails it through SES to
              contactus@atlwingspot.com only (aws/contact-form/). The
              honeypot name is deliberately bland so no autofill fills it. */}
          <InquiryForm
            fields={FIELDS}
            submitLabel="Send"
            submit={submitContact}
            honeypot="contactReason2"
            cooldownRemaining={cooldownRemaining}
            onCooldownStart={startCooldown}
            successTitle="Thanks, we got it."
            successMessage="Someone from ATL Wing Spot will get back to you by email."
            prefill={prefill}
            note={
              <p className="mform__note">
                We only use your details to answer you.
              </p>
            }
          />
        </div>
      </div>

      <section className="sec-sm ch-paper contact__faq" aria-labelledby="faq-h">
        <div className="wrap wrap-tight">
          <h2 className="dsp dsp-sm" id="faq-h">Good to know.</h2>
          <div className="contact__faqs">
            {FAQS.map((f) => (
              <details key={f.q} className="contact__qa">
                <summary>{f.q}</summary>
                <p>
                  {f.a}{' '}
                  {f.more.external ? (
                    <a className="tlink" href={f.more.href} target="_blank" rel="noopener noreferrer">
                      {f.more.label} <ArrowUpRight size={12} />
                    </a>
                  ) : (
                    <Link className="tlink" to={f.more.to}>{f.more.label}</Link>
                  )}
                </p>
              </details>
            ))}
          </div>
          <div className="contact__faq-acts">
            <JumpButton targetId="contact-form" className="btn btn-orange btn-lg">
              Still have a question? Ask us <ArrowRight />
            </JumpButton>
            <Link className="btn btn-line btn-lg" to={PAGES.locations.path}>Find a shop</Link>
          </div>
        </div>
      </section>
    </div>
  )
}
