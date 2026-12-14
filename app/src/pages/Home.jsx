import { Seo } from '../components/Seo'
import { PAGES } from '../data/routes'
import { organizationData } from '../data/structuredData'
import { Hero } from '../components/Hero'
import { GroupBand } from '../components/GroupBand'
import { WordStripe } from '../components/WordStripe'
import { CraveTrack } from '../components/CraveTrack'
import { SpreadBand } from '../components/SpreadBand'
import { SauceZoom } from '../components/SauceZoom'
import { FlavorStage } from '../components/FlavorStage'
import { CrewCalc } from '../components/CrewCalc'
import { StoryScale } from '../components/StoryScale'
import { LocationsBand } from '../components/LocationsBand'
import { CateringBand } from '../components/CateringBand'
import { FranchiseStrip } from '../components/FranchiseStrip'
import { SocialBand } from '../components/SocialBand'
import { FinalCTA } from '../components/FinalCTA'
import { ContactBand } from '../components/ContactBand'
import { BOX_WORDS, BOX_STRIPE_TONE, TICKER } from '../data/site'

export default function Home() {
  return (
    <>
      <Seo page={PAGES.home} data={organizationData()} />

      {/* cream */}
      <Hero />

      {/* The client's order, top to bottom: two menu sections, find a location,
          the wing calculator, franchising, then the menu spread. */}

      {/* menu 1 — warm cream, the step down out of the hero, on the group shot */}
      <GroupBand />
      {/* our own packaging pattern; colour set by BOX_STRIPE_TONE */}
      <WordStripe words={BOX_WORDS} tone={BOX_STRIPE_TONE} size="md" />
      {/* menu 2 — dark, horizontal category track */}
      <CraveTrack />
      {/* white, split */}
      <LocationsBand />
      {/* orange: the wing calculator */}
      <CrewCalc />
      {/* cyan slim */}
      <FranchiseStrip />
      {/* menu — white, official studio photography, backgrounds blend in */}
      <SpreadBand />

      {/* Not in the client's list, so kept after it in their original order. */}

      {/* signature scroll moment: fall through the slogan into the sauce */}
      <SauceZoom />
      {/* reactive colour */}
      <FlavorStage />
      {/* dark, right-led */}
      <StoryScale />
      {/* full-bleed photography, right-aligned */}
      <CateringBand />
      {/* cream, overlapping */}
      <SocialBand />
      <WordStripe words={TICKER} tone="ink" size="sm" separator="·" speed={44} />
      <ContactBand
        kicker="Catering, feedback, questions"
        heading="Talk to us."
        extra={{ to: '/catering/', label: 'Catering' }}
      />
      {/* cyan takeover */}
      <FinalCTA />
    </>
  )
}
