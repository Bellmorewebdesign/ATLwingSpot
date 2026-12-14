import { useEffect, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { MENU_CATEGORIES, MENU_ITEMS } from '../data/menu'
import { ORDER_URL, ORDER_LABEL } from '../data/site'
import { asset } from '../lib/asset'
import { Seo } from '../components/Seo'
import { ContactBand } from '../components/ContactBand'
import { PAGES } from '../data/routes'
import { menuData } from '../data/structuredData'
import { ArrowRight, Search } from '../components/Icons'
import './Menu.css'

const CATS = MENU_CATEGORIES.filter((c) => c.id !== 'all')
const MENU_DATA = menuData()

/**
 * Every listing in the official pack ships with its own photograph, so the menu
 * is one consistent grid of cards rather than the old split of a few photo
 * features above a list of text-only rows.
 *
 * Name, description, photo, category. No price — intentionally, everywhere.
 */
function Card({ item }) {
  return (
    <li className="mcard">
      {item.image ? (
        <div className="mcard__img">
          <img
            src={asset(item.image)}
            alt={item.name}
            width={item.w}
            height={item.h}
            loading="lazy"
            decoding="async"
          />
        </div>
      ) : (
        /* ATL's pack maps this listing to a photo of a different dish, so the
           card says so rather than showing the wrong food. Same box, same
           footprint, so the grid does not go ragged. */
        <div className="mcard__img mcard__img--none" role="img" aria-label={`${item.name}, no photo available`}>
          <span aria-hidden="true">No photo available</span>
        </div>
      )}
      <div className="mcard__body">
        <h3 className="mcard__name">{item.name}</h3>
        <p className="mcard__desc">{item.desc}</p>
        <a className="mcard__order" href={ORDER_URL} target="_blank" rel="noopener noreferrer">
          {ORDER_LABEL} <ArrowRight />
        </a>
      </div>
    </li>
  )
}

function Grid({ items }) {
  return (
    <ul className="mcat__grid">
      {items.map((i) => <Card key={i.id} item={i} />)}
    </ul>
  )
}

function Section({ cat, items }) {
  if (!items.length) return null
  return (
    <section className="mcat" id={`cat-${cat.id}`}>
      <h2 className="dsp mcat__h">{cat.label}</h2>
      <Grid items={items} />
    </section>
  )
}

export default function Menu() {
  const [params, setParams] = useSearchParams()
  const initial = params.get('cat')
  const [active, setActive] = useState(
    initial && CATS.some((c) => c.id === initial) ? initial : 'all'
  )
  const [q, setQ] = useState('')

  useEffect(() => {
    const next = new URLSearchParams(params)
    if (active === 'all') next.delete('cat')
    else next.set('cat', active)
    setParams(next, { replace: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active])

  const term = q.trim().toLowerCase()
  const searching = term.length > 0

  const found = useMemo(
    () =>
      searching
        ? MENU_ITEMS.filter(
            (i) => i.name.toLowerCase().includes(term) || i.desc.toLowerCase().includes(term)
          )
        : [],
    [term, searching]
  )

  /**
   * Picking a category swaps the whole list for a different, usually much
   * shorter one. Keeping the scroll position means you land in the middle of a
   * section you did not pick, or past the end of it looking at nothing, so a
   * category reads like a new page and opens at the top like one. Route changes
   * already do this through ScrollToTop; a category only moves a search param,
   * which that component does not watch.
   *
   * Every click goes through here, including Everything while a search is up,
   * which leaves the category unchanged but still replaces what is on screen.
   */
  const choose = (id) => {
    setActive(id)
    setQ('')
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
  }

  const shown = active === 'all' ? CATS : CATS.filter((c) => c.id === active)

  return (
    <div className="page menu ch-cream">
      <Seo page={PAGES.menu} data={MENU_DATA} />

      <header className="mast wrap menu__mast">
        <h1 className="dsp dsp-lg">Menu</h1>
        <p className="menu__sub">Everything is fried once you order it, then tossed in whichever sauce or rub you pick.</p>
        <p className="fineprint menu__fine">Availability varies by location.</p>
      </header>

      <div className="menu__body wrap">
        {/* Desktop: sticky rail. Mobile: horizontal tab strip. */}
        <aside className="mrail">
          <div className="mrail__search">
            <Search size={17} />
            <input
              type="search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Search the menu"
              aria-label="Search the menu"
            />
          </div>
          <nav className="mrail__cats" aria-label="Menu categories">
            <button
              className={`mrail__cat ${active === 'all' && !searching ? 'on' : ''}`}
              onClick={() => choose('all')}
            >
              Everything
            </button>
            {CATS.map((c) => (
              <button
                key={c.id}
                className={`mrail__cat ${active === c.id && !searching ? 'on' : ''}`}
                onClick={() => choose(c.id)}
              >
                {c.label}
              </button>
            ))}
          </nav>
        </aside>

        <div className="menu__content">
          {searching ? (
            <section className="mcat">
              <h2 className="dsp mcat__h">
                {found.length} {found.length === 1 ? 'match' : 'matches'}
              </h2>
              {found.length > 0 ? (
                <Grid items={found} />
              ) : (
                <p className="menu__empty">Nothing by that name. Try “wings”, “waffles” or “shake”.</p>
              )}
            </section>
          ) : (
            shown.map((c) => (
              <Section key={c.id} cat={c} items={MENU_ITEMS.filter((i) => i.cat === c.id)} />
            ))
          )}
        </div>
      </div>

      <ContactBand
        kicker="Questions about the menu?"
        heading="Just ask."
        sub="Menu items and sauces vary by shop. Ask about a dish, a shop or a big order and we will get back to you by email."
        extra={{ to: '/locations/', label: 'Find a shop' }}
      />
    </div>
  )
}
