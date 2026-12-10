import { Link } from 'react-router-dom'
import { SOCIAL, BRAND } from '../data/site'
import { LOCATIONS } from '../data/locations'
import { Seo } from '../components/Seo'
import { PAGES } from '../data/routes'
import { InquiryForm } from '../components/InquiryForm'
import { submitContact, cooldownRemaining, startCooldown } from '../lib/contactSubmit'
import { Instagram, TikTok, ArrowUpRight } from '../components/Icons'
import './Contact.css'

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
    options: LOCATIONS.map((l) => `${l.name}, ${l.city}, ${l.state}`),
    placeholder: 'Pick a location',
  },
]

export default function Contact() {
  return (
    <div className="page contact ch-cream">
      <Seo page={PAGES.contact} />

      <div className="wrap contact__grid">
        <div className="contact__side">
          <h1 className="dsp dsp-md contact__h1">Say<br />something.</h1>
          <p className="contact__sub">
            Orders, catering, franchising, or the wings were good and you want us to know.
          </p>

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

        <div className="contact__card">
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
            note={
              <p className="mform__note">
                We only use your details to answer you.
              </p>
            }
          />
        </div>
      </div>
    </div>
  )
}
