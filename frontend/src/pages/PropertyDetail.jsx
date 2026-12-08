import { useParams, Link } from 'react-router-dom'
import { useState, useEffect, useRef } from 'react'
import {
  MapPin, CheckCircle, ShieldCheck, FileText, Maximize, Zap,
  AlertCircle, History, ExternalLink, User, Building2, Landmark, Lock
} from 'lucide-react'
import { useWallet } from '../context/WalletContext'
import {
  apiFetch, explorer, formatPrice, getStatusBadge,
  mapListingToProperty, STATUS_LABEL
} from '../utils/api'
import './PropertyDetail.css'

export default function PropertyDetail() {
  const { id } = useParams()
  const { wallet, isConnected, connect } = useWallet()

  const [loading, setLoading] = useState(false)
  const [successMsg, setSuccessMsg] = useState('')
  const [errorMsg, setErrorMsg] = useState('')
  const [property, setProperty] = useState(null)
  const [offerAmount, setOfferAmount] = useState('')
  const [fetchLoading, setFetchLoading] = useState(true)
  const [showHistory, setShowHistory] = useState(false)
  const historyRef = useRef(null)

  useEffect(() => {
    setFetchLoading(true)
    apiFetch(`/api/listings/${id}`)
      .then(({ ok, data }) => {
        if (ok && data.success && data.data) {
          const mapped = mapListingToProperty(data.data)
          setProperty(mapped)
          setOfferAmount(String(mapped.price || ''))
        }
      })
      .catch(console.error)
      .finally(() => setFetchLoading(false))
  }, [id])

  if (fetchLoading) {
    return (
      <div className="container text-center section">
        <div className="spinner spinner-lg" style={{ margin: '0 auto' }} />
      </div>
    )
  }

  if (!property) {
    return (
      <div className="container text-center section">
        <h2>Property not found</h2>
        <Link to="/marketplace" className="btn btn-primary mt-12">Back to Marketplace</Link>
      </div>
    )
  }

  const isFlat = property.type === 'flat'
  const isOwner = isConnected && wallet?.address === property.owner_wallet
  const canBuy = isConnected && !isOwner && property.status === 'listed'
  const ownershipQuery = property.token_id || property.rera_id || property.rtc_number || ''

  const handleInterest = async (e) => {
    e.preventDefault()
    if (!isConnected) return connect()
    setErrorMsg('')
    const parsedAmt = Number(offerAmount)
    if (!parsedAmt || parsedAmt <= 0) {
      setErrorMsg('Please enter a valid offer amount in ALGO.')
      return
    }
    try {
      setLoading(true)
      const { ok, data } = await apiFetch('/api/buy-request', {
        method: 'POST',
        body: JSON.stringify({
          listing_id: property.id,
          buyer_wallet: wallet.address,
          buyer_name: wallet.name || 'Anonymous',
          amount: parsedAmt,
        }),
      })
      if (ok && data.success) {
        setSuccessMsg('Purchase request sent securely to the owner!')
      } else {
        setErrorMsg(data.error || 'Could not send purchase request.')
      }
    } catch {
      setErrorMsg('Network error while sending request.')
    } finally {
      setLoading(false)
    }
  }

  const handleToggleHistory = () => {
    setShowHistory(true)
    setTimeout(() => historyRef.current?.scrollIntoView({ behavior: 'smooth' }), 50)
  }

  return (
    <div className="pd-page">
      <div className="pd-banner">
        <div className="container">
          <div className="pd-breadcrumb">
            <Link to="/">Home</Link>
            <span className="sep">/</span>
            <Link to="/marketplace">Marketplace</Link>
            <span className="sep">/</span>
            <span className="cur">{property.title}</span>
          </div>
        </div>
      </div>

      <div className="container pd-main anim-fade">
        <div className="pd-grid">
          <div className="pd-left">
            <div className="pd-hero-img card">
              <div className="pd-hero-emoji">{isFlat ? '🏢' : '🌾'}</div>
              <div className="pd-badges">
                <span className={`badge badge-${getStatusBadge(property.status)}`}>
                  {STATUS_LABEL[property.status] || property.status}
                </span>
                <span className="badge badge-gray mx-top">
                  {isFlat ? <Building2 size={11} className="mr-1" /> : <Landmark size={11} className="mr-1" />}
                  {isFlat ? 'Flat' : (property.land_type || 'Land')}
                </span>
              </div>
            </div>

            <div className="pd-content mt-12">
              <div className="flex justify-between items-start">
                <div>
                  <h1 className="pd-title">{property.title}</h1>
                  <div className="pd-location">
                    <MapPin size={16} />
                    {property.location.locality}
                    {property.location.taluk ? `, ${property.location.taluk}` : ''}, {property.location.city}, {property.location.state}
                  </div>
                </div>
                <div className="pd-price-lg">{formatPrice(property.price)}</div>
              </div>

              <div className="divider my-24" />

              <h3 className="section-title" style={{ fontSize: '1.4rem' }}>Overview</h3>
              <p className="pd-desc">{property.description}</p>

              <div className="pd-specs-grid mt-12">
                <div className="pd-spec-box">
                  <div className="pd-spec-icon"><Maximize size={18} /></div>
                  <div>
                    <div className="pd-spec-lbl">Area</div>
                    <div className="pd-spec-val">{property.area} {property.area_unit}</div>
                  </div>
                </div>
                {isFlat && property.unit_no && (
                  <div className="pd-spec-box">
                    <div className="pd-spec-icon">🏠</div>
                    <div>
                      <div className="pd-spec-lbl">Unit No</div>
                      <div className="pd-spec-val">Flat {property.unit_no}</div>
                    </div>
                  </div>
                )}
                {!isFlat && property.land_type && (
                  <div className="pd-spec-box">
                    <div className="pd-spec-icon">🌱</div>
                    <div>
                      <div className="pd-spec-lbl">Land Type</div>
                      <div className="pd-spec-val">{property.land_type}</div>
                    </div>
                  </div>
                )}
                <div className="pd-spec-box">
                  <div className="pd-spec-icon"><ShieldCheck size={18} /></div>
                  <div>
                    <div className="pd-spec-lbl">Encumbrance</div>
                    <div className="pd-spec-val" style={{ textTransform: 'capitalize' }}>
                      {property.encumbrance_status || 'clear'}
                    </div>
                  </div>
                </div>
                <div className="pd-spec-box">
                  <div className="pd-spec-icon">⏱️</div>
                  <div>
                    <div className="pd-spec-lbl">UTR Window</div>
                    <div className="pd-spec-val">{property.expiry_days} days</div>
                  </div>
                </div>
              </div>

              <h3 className="section-title mt-24" style={{ fontSize: '1.4rem', marginTop: 32 }}>Verified Highlights</h3>
              <div className="pd-amenities">
                {property.amenities.map((a) => (
                  <div key={a} className="pd-amenity-chip"><CheckCircle size={14} /> {a}</div>
                ))}
              </div>

              {/* Ownership & Transfer History Section */}
              <div ref={historyRef} className="card mt-24" style={{ marginTop: 32 }}>
                <div className="card-body">
                  <div className="flex justify-between items-center mb-16">
                    <h3 style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <History size={18} /> On-Chain Ownership History
                    </h3>
                    {!showHistory && property.ownership_history.length > 0 && (
                      <button className="btn btn-ghost btn-sm" onClick={() => setShowHistory(true)}>
                        Expand ({property.ownership_history.length})
                      </button>
                    )}
                  </div>
                  {property.ownership_history.length === 0 ? (
                    <p className="text-sm text-gray">No recorded ownership transfers yet.</p>
                  ) : (
                    <div className="flex flex-col gap-12">
                      {property.ownership_history.map((h) => (
                        <div key={h.id} className="p-12 rounded-md bg-surface-2 border border-border" style={{ padding: 12 }}>
                          <div className="flex justify-between items-center mb-4">
                            <span className="font-bold text-sm">
                              {h.previous_owner_name
                                ? `${h.previous_owner_name} → ${h.new_owner_name}`
                                : `Minted to ${h.new_owner_name}`}
                            </span>
                            <span className="text-xs text-gray">
                              {h.transfer_date ? new Date(h.transfer_date).toLocaleString() : ''}
                            </span>
                          </div>
                          <div className="text-xs text-gray mono">
                            Owner Wallet: {h.new_owner_wallet}
                          </div>
                          {h.transaction_signature && (
                            <div className="text-xs mt-4">
                              {h.transaction_signature.startsWith('MINT-') ? (
                                <span className="mono text-gray">{h.transaction_signature}</span>
                              ) : (
                                <a
                                  href={explorer.tx(h.transaction_signature)}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="text-blue mono inline-flex items-center gap-4"
                                >
                                  TXN: {h.transaction_signature.slice(0, 14)}… <ExternalLink size={11} />
                                </a>
                              )}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>

          {/* Sidebar */}
          <div className="pd-sidebar">
            <div className="card pd-verify-card mb-24">
              <div className="cv-head"><ShieldCheck size={18} /> Transparent Verification</div>
              <div className="card-body">
                <div className="vr-row">
                  <div className="vr-lbl">Govt. ID</div>
                  <div className="vr-val mono">
                    {isFlat
                      ? `RERA: ${property.rera_id || 'Verified'}`
                      : `RTC: ${property.rtc_number || property.survey_no}`}
                    <CheckCircle size={12} className="vr-icon-ok" />
                  </div>
                </div>

                {!isFlat && property.survey_no && (
                  <div className="vr-row">
                    <div className="vr-lbl">Survey Number</div>
                    <div className="vr-val mono">{property.survey_no}</div>
                  </div>
                )}

                <div className="vr-row">
                  <div className="vr-lbl">On-Chain Asset</div>
                  <div className="vr-val">
                    {property.token_id ? (
                      <a
                        href={explorer.asset(property.token_id)}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center gap-4 text-primary-dark font-bold"
                      >
                        <Zap size={14} /> ASA {property.token_id}
                        <ExternalLink size={12} className="ml-1" />
                      </a>
                    ) : (
                      <span className="text-gray italic">Not Tokenized</span>
                    )}
                  </div>
                </div>

                <div className="vr-row">
                  <div className="vr-lbl">IPFS Metadata</div>
                  <div className="vr-val mono text-xs">
                    {property.ipfs_cid ? (
                      <a
                        href={explorer.ipfs(property.ipfs_cid)}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center gap-4 text-blue"
                      >
                        {property.ipfs_cid.slice(0, 12)}… <ExternalLink size={12} />
                      </a>
                    ) : 'Pinned on Mint'}
                  </div>
                </div>

                {property.raw_doc_url && (
                  <div className="vr-row">
                    <div className="vr-lbl">Title Document</div>
                    <div className="vr-val text-xs">
                      <a
                        href={property.raw_doc_url}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center gap-4 text-blue"
                      >
                        View Attached Document <ExternalLink size={12} />
                      </a>
                    </div>
                  </div>
                )}

                <Link
                  to={`/ownership-check?q=${encodeURIComponent(ownershipQuery)}&type=${property.type}`}
                  className="btn btn-outline w-full mt-12 text-sm justify-center"
                >
                  <FileText size={14} /> Run Full Govt Ownership Check
                </Link>
              </div>
            </div>

            <div className="card mb-24">
              <div className="card-body">
                <h4 className="flex items-center gap-8 mb-16"><User size={16} /> Listed By</h4>
                <div className="flex items-center gap-12">
                  <div className="avatar avatar-lg">{property.owner_name.charAt(0)}</div>
                  <div>
                    <div className="font-bold">{property.owner_name}</div>
                    <div className="text-sm text-gray mono mt-4" title={property.owner_wallet}>
                      {property.owner_wallet
                        ? `${property.owner_wallet.slice(0, 8)}…${property.owner_wallet.slice(-6)}`
                        : ''}
                    </div>
                    {property.kyc_verified && (
                      <div className="flex items-center gap-4 text-success text-xs font-bold mt-4">
                        <CheckCircle size={12} /> KYC VERIFIED
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>

            <div className="card pd-action-card">
              <div className="card-body">
                <div className="font-display font-bold text-2xl mb-8">{formatPrice(property.price)}</div>

                {isOwner ? (
                  <div className="alert alert-info mb-16">
                    <AlertCircle size={16} /> You own this listing.
                  </div>
                ) : property.status === 'escrow' ? (
                  <div className="alert alert-warning mb-16">
                    <Lock size={16} /> This property is currently locked in an active escrow.
                  </div>
                ) : property.status === 'sold' ? (
                  <div className="alert alert-gray mb-16">
                    <CheckCircle size={16} /> This property has been sold.
                  </div>
                ) : null}

                {errorMsg && (
                  <div className="alert alert-error mb-16">
                    <AlertCircle size={16} /> {errorMsg}
                  </div>
                )}

                {successMsg ? (
                  <div className="alert alert-success">
                    <CheckCircle size={16} /> {successMsg}
                  </div>
                ) : canBuy ? (
                  <form onSubmit={handleInterest}>
                    <div className="form-group mb-16">
                      <label className="form-label">Your Offer Amount (ALGO)</label>
                      <input
                        type="number"
                        step="0.0001"
                        min="0.0001"
                        required
                        className="form-input"
                        value={offerAmount}
                        onChange={(e) => setOfferAmount(e.target.value)}
                      />
                    </div>
                    <button
                      type="submit"
                      className="btn btn-primary btn-lg w-full justify-center"
                      disabled={loading}
                    >
                      {loading ? <><div className="spinner border-dark" /> Sending…</> : 'Request to Buy'}
                    </button>
                    <p className="text-xs text-gray text-center mt-12 line-height-tight">
                      The owner receives your offer via the Atomic Escrow generator. No funds move until escrow starts.
                    </p>
                  </form>
                ) : !isConnected ? (
                  <button className="btn btn-blue w-full justify-center" onClick={connect}>
                    Connect Wallet to Buy
                  </button>
                ) : null}

                <div className="divider my-16" />

                <button
                  type="button"
                  className="btn btn-ghost w-full justify-center text-sm"
                  onClick={handleToggleHistory}
                >
                  <History size={16} /> View Transaction History ({property.ownership_history.length})
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
