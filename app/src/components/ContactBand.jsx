import { Link } from 'react-router-dom'
import { contactHref } from '../lib/contactLink'
import { ArrowRight } from './Icons'
import './ContactBand.css'

/**
 * A short "talk to us" band that sends people to the contact form.
 *
 * Placed near the end of most pages so the form is never more than one tap
 * away. `topic` preselects the form's topic; `extra` adds a second button
 * (an object with `to` and `label`) for the page's other natural next step.
 */
export function ContactBand({
  kicker = 'Questions?',
  heading = 'Talk to us.',
  sub = 'Orders, catering, a shop, or the wings were good and you want us to know. Send a note and we will get back to you by email.',
  topic,
  shop,
  cta = 'Contact us',
  extra,
  tone = 'ch-paper',
}) {
  return (
    <section className={`sec-sm ${tone} ctband`} aria-labelledby="ctband-h">
      <div className="wrap wrap-tight ctband__in">
        <div className="ctband__copy">
          <p className="kicker ctband__kick">{kicker}</p>
          <h2 className="dsp dsp-sm ctband__h" id="ctband-h">{heading}</h2>
          <p className="ctband__sub">{sub}</p>
        </div>
        <div className="ctband__acts">
          <Link className="btn btn-orange btn-lg" to={contactHref({ topic, shop })}>
            {cta} <ArrowRight />
          </Link>
          {extra && (
            <Link className="btn btn-line btn-lg" to={extra.to}>{extra.label}</Link>
          )}
        </div>
      </div>
    </section>
  )
}
