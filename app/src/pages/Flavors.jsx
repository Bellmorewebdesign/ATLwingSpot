import { Seo } from '../components/Seo'
import { ContactBand } from '../components/ContactBand'
import { PAGES } from '../data/routes'
import { FlavorStage } from '../components/FlavorStage'
import { SauceMeter } from '../components/SauceMeter'
import './Flavors.css'

export default function Flavors() {
  return (
    <div className="page flav">
      <Seo page={PAGES.flavors} />

      {/* the page's main heading */}
      <FlavorStage heading="Pick your flavor." as="h1" />

      {/* The client's full heat chart, hottest to mildest */}
      <SauceMeter />

      <section className="sec-sm ch-cream">
        <div className="wrap">
          <p className="fineprint flav__fine">
            Sauces rotate and vary by shop. Ask what&rsquo;s on the board today.
          </p>
        </div>
      </section>

      <ContactBand
        kicker="Got a favorite?"
        heading="Tell us about it."
        sub="Ask what's on the board at your shop, suggest a sauce, or tell us which one you can't stop ordering."
        extra={{ to: '/menu/', label: 'See the menu' }}
      />
    </div>
  )
}
