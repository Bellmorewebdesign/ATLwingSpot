import { Seo } from '../components/Seo'
import { ContactBand } from '../components/ContactBand'
import { PAGES } from '../data/routes'
import { locationsData } from '../data/structuredData'
import { LocationFinder } from '../components/LocationFinder'
import { LOCATIONS, COMING_SOON, NOW_OPEN } from '../data/locations'
import { ORDER_URL, ORDER_LABEL } from '../data/site'
import './Locations.css'

const LOCATIONS_DATA = locationsData()

export default function Locations() {
  return (
    <div className="page locs ch-cream">
      <Seo page={PAGES.locations} data={LOCATIONS_DATA} />

      <header className="mast wrap">
        <h1 className="dsp dsp-lg">Find your<br /><span className="t-cyan">ATL.</span></h1>
        <p className="mast__sub">Put in your ZIP for the closest shop, or browse all {LOCATIONS.length} below.</p>
      </header>

      {/* One search box: the finder takes a ZIP (closest shops) or a town name. */}
      <div className="wrap locs__body">
        <LocationFinder />

        {/* Open, but no address or hours on file yet: city and state only. */}
        {NOW_OPEN.length > 0 && (
          <section className="soon soon--open" aria-labelledby="open-h">
            <h2 className="dsp soon__h" id="open-h">Now open</h2>
            <p className="soon__sub">Our newest shops are serving now.</p>
            <ul className="soon__list">
              {NOW_OPEN.map((s) => (
                <li key={`${s.city}-${s.state}`} className="soon__item">
                  <span>
                    <span className="soon__city">{s.city}</span>
                    <span className="soon__state soon__state--inline">{s.state}</span>
                  </span>
                  <a className="soon__order" href={ORDER_URL} target="_blank" rel="noopener noreferrer">
                    {ORDER_LABEL}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* Announced shops that are not open yet: city and state only. */}
        <section className="soon" aria-labelledby="soon-h">
          <h2 className="dsp soon__h" id="soon-h">Coming soon</h2>
          <p className="soon__sub">New ATL Wing Spot shops on the way.</p>
          <ul className="soon__list">
            {COMING_SOON.map((s) => (
              <li key={`${s.city}-${s.state}`} className="soon__item">
                <span className="soon__city">{s.city}</span>
                <span className="soon__state">{s.state}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <ContactBand
        kicker="No shop near you yet?"
        heading="Let us know."
        sub="Ask about a shop, tell us where we should open next, or look into opening one yourself."
        topic="location"
        extra={{ to: '/franchise/', label: 'Franchise opportunities' }}
      />
    </div>
  )
}
