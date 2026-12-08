import { useState, useEffect } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  ShieldCheck, Search, Zap, Building2, MapPin, ArrowRight
} from 'lucide-react'
import { apiFetch, mapListingToProperty } from '../utils/api'
import PropertyCard from '../components/PropertyCard'
import './Home.css'

export default function Home() {
  const navigate = useNavigate()
  const [searchQuery, setSearchQuery] = useState('')
  const [propType, setPropType] = useState('all')
  const [featured, setFeatured] = useState([])

  useEffect(() => {
    apiFetch('/api/listings?status=listed')
      .then(({ ok, data }) => {
        if (ok && data.success && Array.isArray(data.data)) {
          setFeatured(data.data.slice(0, 3).map(mapListingToProperty))
        }
      })
      .catch(() => {})
  }, [])

  const handleSearch = (e) => {
    e.preventDefault()
    const params = new URLSearchParams()
    if (searchQuery.trim()) params.set('q', searchQuery.trim())
    if (propType !== 'all') params.set('type', propType)
    const qs = params.toString()
    navigate(qs ? `/marketplace?${qs}` : '/marketplace')
  }

  return (
    <div className="home-page">
      {/* ── Hero Section ── */}
      <section className="hero-section">
        <div className="container hero-inner">
          <div className="hero-content anim-fade-1">
            <div className="hero-badge">
              <span className="live-dot" /> Tock-IT is Live on Algorand TestNet
            </div>
            <h1 className="hero-title">
              Buy and Sell <span>Verified</span> Properties on Blockchain
            </h1>
            <p className="hero-subtitle">
              India&apos;s decentralized real estate marketplace. Tokenized flats and lands,
              verified government ownership, and atomic escrow settlement.
            </p>

            <div className="hero-actions">
              <Link to="/marketplace" className="btn btn-primary btn-lg">
                Explore Properties
              </Link>
              <Link to="/sell" className="btn btn-outline btn-lg">
                Sell Property
              </Link>
            </div>
          </div>

          <div className="hero-visual anim-fade-2">
            <div className="search-mock card">
              <div className="card-body">
                <h3>Quick Search</h3>
                <form className="sm-form" onSubmit={handleSearch}>
                  <div className="form-group">
                    <label className="form-label">Location, RERA ID, or Survey No</label>
                    <div className="input-with-icon">
                      <MapPin size={16} className="icon" />
                      <input
                        type="text"
                        className="form-input"
                        placeholder="e.g. Begur, PRM/KA/RERA/001..."
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                      />
                    </div>
                  </div>
                  <div className="form-group">
                    <label className="form-label">Property Type</label>
                    <select
                      className="form-input form-select"
                      value={propType}
                      onChange={(e) => setPropType(e.target.value)}
                    >
                      <option value="all">All Types</option>
                      <option value="flat">Flats &amp; Apartments</option>
                      <option value="land">Land Parcels</option>
                    </select>
                  </div>
                  <button type="submit" className="btn btn-blue w-full btn-lg" style={{ marginTop: 8 }}>
                    <Search size={16} /> Search Properties
                  </button>
                </form>
              </div>
            </div>

            <div className="decor-circle dc-1"></div>
            <div className="decor-circle dc-2"></div>
          </div>
        </div>
      </section>

      {/* ── How It Works ── */}
      <section className="section bg-light">
        <div className="container">
          <div className="text-center anim-fade">
            <h2 className="section-title">How Tock-IT Works</h2>
            <p className="section-sub">A unified platform to verify, list, and trade real estate securely without middlemen.</p>
          </div>

          <div className="grid-4 mt-12 anim-fade-1" style={{ marginTop: 48 }}>
            <div className="process-card card card-hover">
              <div className="card-body text-center">
                <div className="pc-icon">1</div>
                <h4>Complete KYC</h4>
                <p>Connect your Pera Wallet and complete PAN + Email OTP verification to unlock trading.</p>
              </div>
            </div>
            <div className="process-card card card-hover">
              <div className="card-body text-center">
                <div className="pc-icon">2</div>
                <h4>Verify Property</h4>
                <p>Check government records instantly. Flats via RERA ID, land via RTC or Survey Number.</p>
              </div>
            </div>
            <div className="process-card card card-hover">
              <div className="card-body text-center">
                <div className="pc-icon">3</div>
                <h4>List or Buy</h4>
                <p>Tokenize properties as Algorand ASAs pinned to IPFS, or send purchase offers.</p>
              </div>
            </div>
            <div className="process-card card card-hover">
              <div className="card-body text-center">
                <div className="pc-icon">4</div>
                <h4>Atomic Settlement</h4>
                <p>PyTeal LogicSig smart contracts swap tokens and ALGO atomically with UTR finality.</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── Featured Properties ── */}
      {featured.length > 0 && (
        <section className="section">
          <div className="container">
            <div className="flex justify-between items-center mb-24" style={{ marginBottom: 32 }}>
              <div>
                <h2 className="section-title">Featured Listings</h2>
                <p className="section-sub">Verified properties currently available on-chain.</p>
              </div>
              <Link to="/marketplace" className="btn btn-outline">
                View All <ArrowRight size={15} />
              </Link>
            </div>
            <div className="grid-3">
              {featured.map((prop) => (
                <PropertyCard key={prop.id} property={prop} />
              ))}
            </div>
          </div>
        </section>
      )}

      {/* ── Why Trust Us ── */}
      <section className="section bg-light border-y">
        <div className="container container-sm text-center anim-fade">
          <div className="section-chip"><ShieldCheck size={14} /> Built on Trust</div>
          <h2 className="section-title">Why Trust Tock-IT?</h2>
          <p className="section-sub" style={{ marginBottom: 40 }}>
            Real estate transactions are historically slow and prone to double-selling. We solve this on Algorand.
          </p>

          <div className="trust-grid">
            <div className="trust-item card">
              <div className="card-body">
                <Building2 size={24} className="trust-icon" />
                <h4>Verified Ownership</h4>
                <p>Every property is cross-checked with Indian RERA and Land Revenue (RTC) records before listing.</p>
              </div>
            </div>
            <div className="trust-item card">
              <div className="card-body">
                <Zap size={24} className="trust-icon" />
                <h4 style={{ display: 'flex', alignItems: 'center', gap: 6, justifyContent: 'center' }}>
                  Atomic Escrow <span className="badge badge-success">Live</span>
                </h4>
                <p>PyTeal smart contracts hold buyer ALGO and seller ASA, swapping them atomically in a single group transaction.</p>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ── Final CTA ── */}
      <section className="section cta-section">
        <div className="container text-center anim-fade">
          <h2>Ready to transform your real estate experience?</h2>
          <p>Verify ownership records instantly or tokenize and trade your property on Algorand.</p>
          <div className="flex justify-center gap-12 mt-12" style={{ marginTop: 24 }}>
            <Link to="/sell" className="btn btn-primary btn-lg">List Your Property</Link>
            <Link to="/ownership-check" className="btn btn-outline btn-lg" style={{ background: 'transparent', color: '#fff', borderColor: 'rgba(255,255,255,0.3)' }}>Verify an Ownership</Link>
          </div>
        </div>
      </section>
    </div>
  )
}
