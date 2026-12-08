import { useState, useEffect, useCallback } from 'react'
import { useSearchParams, Link, useNavigate } from 'react-router-dom'
import {
  LayoutList, ShoppingBag, Lock, ShieldCheck, Zap,
  ArrowRight, ExternalLink, CheckCircle, Building2, Edit3, AlertCircle
} from 'lucide-react'
import { useWallet } from '../context/useWallet'
import {
  apiFetch, explorer, formatPrice, getStatusBadge,
  mapListingToProperty, STATUS_LABEL
} from '../utils/api'
import './Activity.css'

export default function Activity() {
  const { wallet, isConnected, connect, refreshWallet } = useWallet()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const tab = searchParams.get('tab') || 'listings'

  const [myListings, setMyListings] = useState([])
  const [myPortfolio, setMyPortfolio] = useState([])
  const [myRequests, setMyRequests] = useState([])
  const [myEscrow, setMyEscrow] = useState([])
  const [showAllRequests, setShowAllRequests] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busyId, setBusyId] = useState(null)

  const [editingPriceId, setEditingPriceId] = useState(null)
  const [editPriceVal, setEditPriceVal] = useState('')

  const fetchData = useCallback(async () => {
    if (!wallet?.address) return
    try {
      setLoading(true)
      const [resList, resPort, resReq, resBuyerReq, resEsc] = await Promise.all([
        apiFetch(`/api/seller-properties/${wallet.address}`),
        apiFetch(`/api/portfolio/${wallet.address}`),
        apiFetch(`/api/seller-requests/${wallet.address}`),
        apiFetch(`/api/buyer-requests/${wallet.address}`),
        apiFetch(`/api/escrows/${wallet.address}`),
      ])

      if (resList.ok && resList.data.success) {
        const mapped = (resList.data.data || []).map(mapListingToProperty)
        setMyListings(mapped.filter((l) => l.status !== 'sold' && l.status !== 'cancelled'))
      }

      if (resPort.ok && resPort.data.success) {
        setMyPortfolio(resPort.data.data || [])
      }

      const allRequests = []
      if (resReq.ok && resReq.data.success) {
        allRequests.push(...(resReq.data.data || []).map((r) => ({ ...r, role: 'seller' })))
      }
      if (resBuyerReq.ok && resBuyerReq.data.success) {
        allRequests.push(...(resBuyerReq.data.data || []).map((r) => ({ ...r, role: 'buyer' })))
      }
      allRequests.sort((a, b) => new Date(b.created_at || 0) - new Date(a.created_at || 0))
      setMyRequests(allRequests)

      if (resEsc.ok && resEsc.data.success) {
        setMyEscrow(resEsc.data.data || [])
      }
    } catch (e) {
      console.error('Error fetching activity:', e)
    } finally {
      setLoading(false)
    }
  }, [wallet?.address])

  useEffect(() => {
    fetchData()
  }, [fetchData])

  const handleAcceptDeal = async (reqId) => {
    setBusyId(reqId)
    try {
      const { ok, data } = await apiFetch('/api/accept-deal', {
        method: 'POST',
        body: JSON.stringify({ request_id: reqId, seller_wallet: wallet.address }),
      })
      if (ok && data.success) {
        await fetchData()
        setSearchParams({ tab: 'escrow' })
      } else {
        alert('Action failed: ' + (data.error || 'Unknown error'))
      }
    } catch {
      alert('Network error')
    } finally {
      setBusyId(null)
    }
  }

  const handleDeclineDeal = async (reqId) => {
    if (!window.confirm('Decline this purchase request?')) return
    setBusyId(reqId)
    try {
      const { ok, data } = await apiFetch('/api/decline-deal', {
        method: 'POST',
        body: JSON.stringify({ request_id: reqId }),
      })
      if (ok && data.success) {
        await fetchData()
      } else {
        alert('Action failed: ' + data.error)
      }
    } catch {
      alert('Network error')
    } finally {
      setBusyId(null)
    }
  }

  const handleListToggle = async (propertyId, makeListed) => {
    setBusyId(propertyId)
    try {
      const endpoint = makeListed ? '/api/list-property' : '/api/unlist-property'
      const { ok, data } = await apiFetch(endpoint, {
        method: 'POST',
        body: JSON.stringify({ property_id: propertyId, seller_wallet: wallet.address }),
      })
      if (ok && data.success) {
        await fetchData()
      } else {
        alert('Action failed: ' + data.error)
      }
    } catch {
      alert('Network error')
    } finally {
      setBusyId(null)
    }
  }

  const handleSavePrice = async (propertyId) => {
    const num = Number(editPriceVal)
    if (!num || num <= 0) return alert('Enter a valid price in ALGO')
    setBusyId(propertyId)
    try {
      const { ok, data } = await apiFetch('/api/update-listing-price', {
        method: 'POST',
        body: JSON.stringify({ property_id: propertyId, seller_wallet: wallet.address, price: num }),
      })
      if (ok && data.success) {
        setEditingPriceId(null)
        await fetchData()
      } else {
        alert('Failed to update price: ' + data.error)
      }
    } catch {
      alert('Network error')
    } finally {
      setBusyId(null)
    }
  }

  const handleExpireEscrow = async (escrowId) => {
    if (!window.confirm('Buyer defaulted past expiry? This will clawback the frozen ASA to your wallet.')) return
    setBusyId(escrowId)
    try {
      const { ok, data } = await apiFetch('/api/escrow/expire', {
        method: 'POST',
        body: JSON.stringify({ escrow_id: escrowId, caller_wallet: wallet.address }),
      })
      if (ok && data.success) {
        alert('Escrow clawed back and property relisted!')
        await fetchData()
        await refreshWallet()
      } else {
        alert('Clawback failed: ' + data.error)
      }
    } catch {
      alert('Network error')
    } finally {
      setBusyId(null)
    }
  }

  if (!isConnected) {
    return (
      <div className="container section text-center">
        <h2>Please Connect Wallet</h2>
        <p className="text-gray mt-12 mb-24">Connect your wallet to view your activity.</p>
        <button className="btn btn-blue" onClick={connect}>Connect Wallet</button>
      </div>
    )
  }

  const pendingRequests = myRequests.filter((r) => r.status === 'pending')
  const displayedRequests = showAllRequests ? myRequests : pendingRequests

  const TABS = [
    { id: 'listings', label: 'My Listings', icon: LayoutList, count: myListings.length },
    { id: 'portfolio', label: 'Owned Assets', icon: Building2, count: myPortfolio.length },
    { id: 'requests', label: 'Purchase Requests', icon: ShoppingBag, count: pendingRequests.length },
    { id: 'escrow', label: 'Escrow Transactions', icon: Lock, count: myEscrow.filter((e) => e.status !== 'cancelled').length },
    { id: 'kyc', label: 'KYC Status', icon: ShieldCheck, count: null },
  ]

  return (
    <div className="activity-page pb-80">
      <div className="mk-header pb-40">
        <div className="container anim-fade">
          <h1>My Activity</h1>
          <p>Manage listings, owned property tokens, purchase requests, and escrow settlements.</p>
        </div>
      </div>

      <div className="container mt-min-40">
        <div className="act-layout">
          <div className="act-sidebar card p-16 shadow-lg anim-fade">
            <div className="flex flex-col gap-4">
              {TABS.map((item) => {
                const TabIcon = item.icon
                return (
                  <button
                    key={item.id}
                    className={`act-nav-item ${tab === item.id ? 'active' : ''}`}
                    onClick={() => setSearchParams({ tab: item.id })}
                  >
                    <TabIcon size={16} />
                    <span className="flex-1 text-left font-weight-500">{item.label}</span>
                    {item.count !== null && <span className="act-badge">{item.count}</span>}
                  </button>
                )
              })}
            </div>

            <div className="divider my-16" />

            <div className="p-12 bg-primary-muted rounded-md border border-primary-dark">
              <div className="text-xs text-primary-deep font-bold flex items-center gap-6 mb-8 uppercase">
                <Zap size={14} /> Connected Wallet
              </div>
              <div className="mono text-sm font-bold text-dark mb-4">{wallet.short}</div>
              <div className="text-xs text-gray">{Number(wallet.algo_balance || 0).toLocaleString()} ALGO</div>
            </div>
          </div>

          <div className="act-content anim-fade-1">
            {loading && (
              <div className="card p-40 text-center mb-24">
                <div className="spinner spinner-lg" style={{ margin: '0 auto' }} />
              </div>
            )}

            {/* --- LISTINGS TAB --- */}
            {!loading && tab === 'listings' && (
              <div className="card shadow-lg mb-24">
                <div className="p-24 border-b border-border flex justify-between items-center">
                  <h3 className="flex items-center gap-8"><LayoutList size={20} className="text-primary-deep" /> My Listed Properties</h3>
                  <Link to="/sell" className="btn btn-primary btn-sm">List New Property</Link>
                </div>
                {myListings.length === 0 ? (
                  <div className="p-40 text-center text-gray">No active property listings yet.</div>
                ) : (
                  <div className="table-wrap" style={{ border: 'none', borderRadius: 0 }}>
                    <table>
                      <thead>
                        <tr>
                          <th>Property</th>
                          <th>Price</th>
                          <th>Status</th>
                          <th>Token ID</th>
                          <th></th>
                        </tr>
                      </thead>
                      <tbody>
                        {myListings.map((p) => (
                          <tr key={p.id}>
                            <td>
                              <div className="font-bold text-sm text-dark">{p.title}</div>
                              <div className="text-xs text-gray mt-4">{p.location.city}</div>
                            </td>
                            <td className="font-bold">
                              {editingPriceId === p.id ? (
                                <div className="flex items-center gap-8">
                                  <input
                                    type="number"
                                    step="0.0001"
                                    className="form-input"
                                    style={{ width: 110, padding: '5px 8px' }}
                                    value={editPriceVal}
                                    onChange={(e) => setEditPriceVal(e.target.value)}
                                  />
                                  <button className="btn btn-primary btn-sm" onClick={() => handleSavePrice(p.id)} disabled={busyId === p.id}>Save</button>
                                  <button className="btn btn-ghost btn-sm" onClick={() => setEditingPriceId(null)}>Cancel</button>
                                </div>
                              ) : (
                                <div className="flex items-center gap-8">
                                  <span>{formatPrice(p.price)}</span>
                                  {(p.status === 'listed' || p.status === 'unlisted') && (
                                    <button
                                      className="btn btn-ghost btn-sm"
                                      title="Edit Price"
                                      onClick={() => { setEditingPriceId(p.id); setEditPriceVal(String(p.price)) }}
                                    >
                                      <Edit3 size={12} />
                                    </button>
                                  )}
                                </div>
                              )}
                            </td>
                            <td>
                              <span className={`badge badge-${getStatusBadge(p.status)}`}>
                                {STATUS_LABEL[p.status] || p.status}
                              </span>
                            </td>
                            <td>
                              {p.token_id ? (
                                <a
                                  href={explorer.asset(p.token_id)}
                                  target="_blank"
                                  rel="noreferrer"
                                  className="font-bold text-xs text-blue flex items-center gap-4"
                                >
                                  <Zap size={10} /> {p.token_id}
                                </a>
                              ) : <span className="text-gray text-xs">—</span>}
                            </td>
                            <td className="text-right flex items-center justify-end gap-8">
                              {p.status === 'unlisted' && (
                                <button
                                  className="btn btn-outline btn-sm"
                                  disabled={busyId === p.id}
                                  onClick={() => handleListToggle(p.id, true)}
                                >
                                  Relist
                                </button>
                              )}
                              {p.status === 'listed' && (
                                <button
                                  className="btn btn-outline btn-sm"
                                  disabled={busyId === p.id}
                                  onClick={() => handleListToggle(p.id, false)}
                                >
                                  Unlist
                                </button>
                              )}
                              <Link to={`/properties/${p.id}`} className="btn btn-ghost btn-sm">
                                View <ExternalLink size={12} className="ml-1" />
                              </Link>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* --- PORTFOLIO TAB --- */}
            {!loading && tab === 'portfolio' && (
              <div className="card shadow-lg mb-24">
                <div className="p-24 border-b border-border flex justify-between items-center">
                  <h3 className="flex items-center gap-8"><Building2 size={20} className="text-primary-deep" /> My Owned Properties</h3>
                  <button className="btn btn-primary btn-sm" onClick={() => navigate('/sell')}>Tokenize / Resell</button>
                </div>
                {myPortfolio.length === 0 ? (
                  <div className="p-40 text-center text-gray">No tokenized properties owned in this wallet yet.</div>
                ) : (
                  <div className="p-24 flex flex-col gap-16">
                    {myPortfolio.map((item) => {
                      const key = item.flat_id || item.rtc_number
                      return (
                        <div key={key} className="p-16 border border-border rounded-md bg-surface-2 flex items-center justify-between" style={{ gap: 16, flexWrap: 'wrap' }}>
                          <div>
                            <div className="font-bold text-dark">{item.property_name}</div>
                            <div className="text-xs text-gray mt-4">
                              {item.location_village}, {item.location_district} · {item.area} {item.area_unit}
                            </div>
                            <div className="text-xs mt-4">
                              <a href={explorer.asset(item.token_id)} target="_blank" rel="noreferrer" className="text-blue font-bold">
                                ASA #{item.token_id} <ExternalLink size={10} style={{ display: 'inline' }} />
                              </a>
                            </div>
                          </div>
                          <div className="flex items-center gap-12">
                            {item.active_listing_status ? (
                              <>
                                <span className={`badge badge-${getStatusBadge(item.active_listing_status)}`}>
                                  {STATUS_LABEL[item.active_listing_status] || item.active_listing_status}
                                </span>
                                <Link to={`/properties/${item.active_listing_id}`} className="btn btn-outline btn-sm">
                                  View Listing
                                </Link>
                              </>
                            ) : (
                              <>
                                <span className="badge badge-success">In Wallet</span>
                                <button className="btn btn-primary btn-sm" onClick={() => navigate('/sell')}>
                                  List for Resale
                                </button>
                              </>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )}

            {/* --- REQUESTS TAB --- */}
            {!loading && tab === 'requests' && (
              <div className="card shadow-lg mb-24">
                <div className="p-24 border-b border-border flex justify-between items-center">
                  <h3 className="flex items-center gap-8"><ShoppingBag size={20} className="text-primary-deep" /> Purchase Requests</h3>
                  <button
                    className="btn btn-ghost btn-sm"
                    onClick={() => setShowAllRequests((v) => !v)}
                  >
                    {showAllRequests ? `Show Pending Only (${pendingRequests.length})` : `Show All History (${myRequests.length})`}
                  </button>
                </div>
                {displayedRequests.length === 0 ? (
                  <div className="p-40 text-center text-gray">No purchase requests found.</div>
                ) : (
                  <div className="p-24 flex flex-col gap-16">
                    {displayedRequests.map((r) => {
                      const isSeller = r.role === 'seller'
                      return (
                        <div key={r.id} className="p-16 border border-border rounded-md bg-surface-2 flex items-center justify-between" style={{ gap: 16, flexWrap: 'wrap' }}>
                          <div>
                            <div className="text-xs text-gray uppercase font-bold mb-8">
                              {isSeller ? 'Incoming offer on your listing' : 'Outgoing offer you submitted'}
                            </div>
                            <div className="font-bold text-dark">{r.property_title}</div>
                            {isSeller ? (
                              <div className="text-sm mt-4">
                                Buyer: {r.buyer_name}{' '}
                                <span className="mono text-xs text-gray ml-4" title={r.buyer_wallet}>
                                  ({r.buyer_wallet ? `${r.buyer_wallet.slice(0, 8)}…${r.buyer_wallet.slice(-6)}` : ''})
                                </span>
                              </div>
                            ) : (
                              <div className="text-sm mt-4">
                                Status: <span className={`badge badge-${getStatusBadge(r.status)}`}>{r.status}</span>
                              </div>
                            )}
                          </div>
                          <div className="text-right">
                            <div className="font-display font-bold text-xl mb-8">{formatPrice(r.amount)}</div>
                            {isSeller ? (
                              r.status === 'pending' ? (
                                <div className="flex gap-8">
                                  <button
                                    className="btn btn-primary btn-sm"
                                    onClick={() => handleAcceptDeal(r.id)}
                                    disabled={busyId === r.id}
                                  >
                                    {busyId === r.id ? 'Deploying…' : 'Accept & Start Escrow'}
                                  </button>
                                  <button
                                    className="btn btn-outline btn-sm"
                                    onClick={() => handleDeclineDeal(r.id)}
                                    disabled={busyId === r.id}
                                  >
                                    Decline
                                  </button>
                                </div>
                              ) : (
                                <span className={`badge badge-${getStatusBadge(r.status)}`}>{r.status}</span>
                              )
                            ) : (
                              <div className="text-sm text-gray">
                                {r.status === 'pending'
                                  ? 'Waiting for seller to accept…'
                                  : r.status === 'accepted'
                                    ? 'Accepted! Go to Escrow tab.'
                                    : `Request ${r.status}`}
                              </div>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )}

            {/* --- ESCROW TAB --- */}
            {!loading && tab === 'escrow' && (
              <div className="card shadow-lg mb-24">
                <div className="p-24 border-b border-border">
                  <h3 className="flex items-center gap-8"><Lock size={20} className="text-primary-deep" /> Escrow Settlements</h3>
                </div>
                {myEscrow.length === 0 ? (
                  <div className="p-40 text-center text-gray">No escrow records found.</div>
                ) : (
                  <div className="p-24 flex flex-col gap-16">
                    {myEscrow.map((e) => {
                      const isSwapped = e.status === 'settled' || e.status === 'completely_settled'
                      const isCancelled = e.status === 'cancelled'
                      const canClawback =
                        e.seller_wallet === wallet.address &&
                        e.status === 'settled' &&
                        !e.utr_number &&
                        e.expires_at &&
                        new Date() > new Date(e.expires_at)

                      return (
                        <div key={e.id} className="p-20 border border-border rounded-lg shadow-sm">
                          <div className="flex justify-between items-start mb-16 border-b border-border pb-16">
                            <div>
                              <div className="font-bold text-lg mb-4">{e.property_title}</div>
                              <div className="text-sm text-gray mono flex items-center gap-6">
                                <Zap size={12} /> Contract: {e.escrow_address}
                              </div>
                            </div>
                            <div className="text-right">
                              <span className={`badge badge-${getStatusBadge(e.status)} mb-8`}>
                                {STATUS_LABEL[e.status] || e.status}
                              </span>
                              <div className="font-bold">{formatPrice(e.amount)}</div>
                            </div>
                          </div>

                          {!isCancelled && (
                            <div className="flex items-center gap-0 mt-8 mb-16">
                              <div className={`flex-1 text-center py-8 text-xs font-bold rounded-l-md ${e.token_locked ? 'bg-success text-white' : 'bg-gray-200 text-gray'}`}>
                                1. Token {e.token_locked ? 'Locked' : 'Pending'}
                              </div>
                              <div className={`flex-1 text-center py-8 text-xs font-bold ${e.payment_locked ? 'bg-success text-white' : 'bg-warning-bg text-warning border-y border-warning-border'}`}>
                                2. Payment {e.payment_locked ? 'Locked' : 'Pending'}
                              </div>
                              <div className={`flex-1 text-center py-8 text-xs font-bold rounded-r-md ${isSwapped ? 'bg-success text-white' : 'bg-gray-200 text-gray'}`}>
                                3. {e.status === 'completely_settled' ? 'Fully Settled' : isSwapped ? 'Swapped' : 'Pending'}
                              </div>
                            </div>
                          )}

                          <div className="flex gap-16">
                            <Link to={`/escrow/${e.id}`} className="btn btn-outline flex-1 justify-center">
                              Track &amp; Manage <ArrowRight size={14} />
                            </Link>
                            {canClawback && (
                              <button
                                className="btn btn-outline flex-1 justify-center"
                                style={{ borderColor: 'var(--clr-error)', color: 'var(--clr-error)' }}
                                onClick={() => handleExpireEscrow(e.id)}
                                disabled={busyId === e.id}
                              >
                                Buyer Defaulted? Clawback Asset
                              </button>
                            )}
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </div>
            )}

            {/* --- KYC TAB --- */}
            {!loading && tab === 'kyc' && (
              wallet.kyc_status === 'verified' ? (
                <div className="card shadow-lg mb-24 p-40 text-center border-success-border">
                  <div className="inline-flex items-center justify-center w-20 h-20 rounded-full bg-success text-white mb-24 shadow-md">
                    <ShieldCheck size={40} />
                  </div>
                  <h2 className="mb-12">Identity Verified</h2>
                  <p className="text-gray mb-32 max-w-md mx-auto">
                    Your identity is verified via PAN and Email OTP. You have full access to list, buy, and settle properties.
                  </p>
                  <div className="inline-block text-left bg-surface-2 p-24 rounded-lg border border-border w-full max-w-md">
                    <div className="flex justify-between border-b border-border pb-12 mb-12">
                      <span className="text-gray text-sm">Full Name</span>
                      <span className="font-bold">{wallet.name}</span>
                    </div>
                    {wallet.pan_number && (
                      <div className="flex justify-between border-b border-border pb-12 mb-12">
                        <span className="text-gray text-sm">Linked PAN</span>
                        <span className="font-bold mono text-sm">{wallet.pan_number}</span>
                      </div>
                    )}
                    {wallet.email && (
                      <div className="flex justify-between border-b border-border pb-12 mb-12">
                        <span className="text-gray text-sm">Email</span>
                        <span className="font-bold text-sm">{wallet.email}</span>
                      </div>
                    )}
                    <div className="flex justify-between border-b border-border pb-12 mb-12">
                      <span className="text-gray text-sm">Connected Wallet</span>
                      <span className="font-bold mono text-sm">{wallet.short}</span>
                    </div>
                    <div className="flex justify-between">
                      <span className="text-gray text-sm">Status</span>
                      <span className="font-bold text-success flex items-center gap-4"><CheckCircle size={14} /> Verified</span>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="card shadow-lg mb-24 p-40 text-center border-warning-border">
                  <div className="inline-flex items-center justify-center w-20 h-20 rounded-full bg-warning-bg text-warning mb-24">
                    <AlertCircle size={40} />
                  </div>
                  <h2 className="mb-12">KYC Verification Pending</h2>
                  <p className="text-gray mb-24 max-w-md mx-auto">
                    Complete PAN and email OTP verification to trade on EZTARA.
                  </p>
                  <Link to="/kyc" className="btn btn-primary btn-lg">Complete KYC Now</Link>
                </div>
              )
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
