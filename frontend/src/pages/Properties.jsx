import { useState, useEffect } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Search, SlidersHorizontal, Building2, Landmark, LayoutGrid
} from 'lucide-react'
import { apiFetch, mapListingToProperty } from '../utils/api'
import PropertyCard from '../components/PropertyCard'
import './Marketplace.css'

export default function Marketplace() {
  const [searchParams, setSearchParams] = useSearchParams()

  const [searchQuery, setSearchQuery] = useState(searchParams.get('q') || '')
  const [typeFilter, setTypeFilter] = useState(searchParams.get('type') || 'all')
  const [statusFilter, setStatusFilter] = useState(searchParams.get('status') || 'all')
  const [sortOrder, setSortOrder] = useState('newest')

  const [properties, setProperties] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    setSearchQuery(searchParams.get('q') || '')
    setTypeFilter(searchParams.get('type') || 'all')
    setStatusFilter(searchParams.get('status') || 'all')
  }, [searchParams])

  useEffect(() => {
    setLoading(true)
    apiFetch('/api/listings')
      .then(({ ok, data }) => {
        if (ok && data.success && Array.isArray(data.data)) {
          setProperties(data.data.map(mapListingToProperty))
        }
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [])

  const updateFilterParam = (key, val) => {
    const next = new URLSearchParams(searchParams)
    if (!val || val === 'all') next.delete(key)
    else next.set(key, val)
    setSearchParams(next, { replace: true })
  }

  const filtered = properties
    .filter((p) => {
      const sq = searchQuery.trim().toLowerCase()
      const matchSearch =
        !sq ||
        p.title.toLowerCase().includes(sq) ||
        p.location.city.toLowerCase().includes(sq) ||
        p.location.locality.toLowerCase().includes(sq) ||
        p.rera_id?.toLowerCase().includes(sq) ||
        p.rtc_number?.toLowerCase().includes(sq) ||
        p.survey_no?.toLowerCase().includes(sq) ||
        String(p.token_id || '').includes(sq)

      const matchType = typeFilter === 'all' || p.type === typeFilter
      const matchStatus = statusFilter === 'all' || p.status === statusFilter
      return matchSearch && matchType && matchStatus
    })
    .sort((a, b) => {
      if (sortOrder === 'price_asc') return a.price - b.price
      if (sortOrder === 'price_desc') return b.price - a.price
      return new Date(b.created_at || 0) - new Date(a.created_at || 0)
    })

  return (
    <div className="marketplace-page">
      <div className="mk-header">
        <div className="container">
          <div className="mk-header-inner text-center anim-fade">
            <h1>Property Marketplace</h1>
            <p>Browse verified, tokenized real estate on the Algorand blockchain.</p>

            <div className="mk-search-bar card mt-12">
              <div className="mk-sb-input">
                <Search size={18} className="mk-sb-icon" />
                <input
                  type="text"
                  placeholder="Search by location, RERA ID, RTC/Survey No, or ASA ID..."
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value)
                    updateFilterParam('q', e.target.value)
                  }}
                />
              </div>
              <button
                type="button"
                className="btn btn-primary btn-lg mk-sb-btn"
                onClick={() => updateFilterParam('q', searchQuery)}
              >
                Search
              </button>
            </div>
          </div>
        </div>
      </div>

      <div className="container" style={{ paddingBottom: 80 }}>
        <div className="mk-filters anim-fade-1">
          <div className="mk-filter-group">
            <span className="mk-filter-label"><SlidersHorizontal size={14} /> Type:</span>
            <div className="tabs">
              <button
                className={`tab-btn ${typeFilter === 'all' ? 'active' : ''}`}
                onClick={() => { setTypeFilter('all'); updateFilterParam('type', 'all') }}
              >
                All
              </button>
              <button
                className={`tab-btn ${typeFilter === 'flat' ? 'active' : ''}`}
                onClick={() => { setTypeFilter('flat'); updateFilterParam('type', 'flat') }}
              >
                <Building2 size={13} style={{ display: 'inline', marginRight: 4, verticalAlign: -2 }} /> Flats
              </button>
              <button
                className={`tab-btn ${typeFilter === 'land' ? 'active' : ''}`}
                onClick={() => { setTypeFilter('land'); updateFilterParam('type', 'land') }}
              >
                <Landmark size={13} style={{ display: 'inline', marginRight: 4, verticalAlign: -2 }} /> Land
              </button>
            </div>
          </div>

          <div className="mk-filter-group">
            <span className="mk-filter-label">Status:</span>
            <div className="tabs">
              <button
                className={`tab-btn ${statusFilter === 'all' ? 'active' : ''}`}
                onClick={() => { setStatusFilter('all'); updateFilterParam('status', 'all') }}
              >
                All
              </button>
              <button
                className={`tab-btn ${statusFilter === 'listed' ? 'active' : ''}`}
                onClick={() => { setStatusFilter('listed'); updateFilterParam('status', 'listed') }}
              >
                Listed (Sale)
              </button>
              <button
                className={`tab-btn ${statusFilter === 'escrow' ? 'active' : ''}`}
                onClick={() => { setStatusFilter('escrow'); updateFilterParam('status', 'escrow') }}
              >
                In Escrow
              </button>
            </div>
          </div>

          <div className="mk-filter-group">
            <span className="mk-filter-label">Sort:</span>
            <select
              className="form-input form-select"
              style={{ width: 'auto', padding: '7px 32px 7px 12px', fontSize: '0.84rem' }}
              value={sortOrder}
              onChange={(e) => setSortOrder(e.target.value)}
            >
              <option value="newest">Newest First</option>
              <option value="price_asc">Price: Low to High</option>
              <option value="price_desc">Price: High to Low</option>
            </select>
          </div>

          <div style={{ flex: 1 }} />

          <div className="mk-results-count">
            <strong>{filtered.length}</strong> properties found
          </div>
        </div>

        {loading ? (
          <div className="text-center section">
            <div className="spinner spinner-lg" style={{ margin: '0 auto' }} />
            <p className="text-gray mt-12">Loading verified properties…</p>
          </div>
        ) : filtered.length === 0 ? (
          <div className="mk-empty text-center anim-fade-2">
            <LayoutGrid size={48} strokeWidth={1} />
            <h3>No properties found</h3>
            <p>Try adjusting your search filters or browse all properties.</p>
            <button
              className="btn btn-outline"
              onClick={() => {
                setSearchQuery('')
                setTypeFilter('all')
                setStatusFilter('all')
                setSearchParams({}, { replace: true })
              }}
              style={{ marginTop: 16 }}
            >
              Clear Filters
            </button>
          </div>
        ) : (
          <div className="grid-3 anim-fade-2">
            {filtered.map((prop) => (
              <PropertyCard key={prop.id} property={prop} />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
