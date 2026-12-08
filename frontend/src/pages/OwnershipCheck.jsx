import { useState, useEffect, useCallback } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Search, ShieldCheck, CheckCircle, AlertCircle, MapPin,
  Minimize, FileText, Zap, Building2, Landmark, ExternalLink, History
} from 'lucide-react'
import { apiFetch, explorer } from '../utils/api'
import './OwnershipCheck.css'

export default function OwnershipCheck() {
  const [searchParams] = useSearchParams()
  const initialQuery = searchParams.get('q') || ''
  const initialType = searchParams.get('type') === 'land' ? 'land' : 'flat'

  const [tab, setTab] = useState(initialType)
  const [inputVal, setInputVal] = useState(initialQuery)
  const [loading, setLoading] = useState(false)
  const [result, setResult] = useState(null)
  const [searched, setSearched] = useState(false)

  const runSearch = useCallback(async (queryStr, searchType) => {
    if (!queryStr.trim()) return
    setLoading(true)
    setSearched(false)
    setResult(null)
    try {
      const { ok, data } = await apiFetch(
        `/api/property-owner?query=${encodeURIComponent(queryStr.trim())}&type=${encodeURIComponent(searchType)}`
      )
      setSearched(true)
      if (ok && data.success && data.data) {
        setResult(data.data)
      } else {
        setResult(null)
      }
    } catch {
      setSearched(true)
      setResult(null)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    if (initialQuery) {
      runSearch(initialQuery, initialType)
    }
  }, [initialQuery, initialType, runSearch])

  const handleSearch = (e) => {
    e.preventDefault()
    runSearch(inputVal, tab)
  }

  return (
    <div className="own-page pb-80">
      <div className="mk-header pb-80">
        <div className="container text-center anim-fade">
          <div className="inline-flex items-center gap-8 mb-16 text-primary-dark font-bold bg-primary-muted px-16 py-8 rounded-full border border-primary-dark">
            <ShieldCheck size={18} /> Official Govt. &amp; Blockchain Record Sync
          </div>
          <h1>Verify Property Ownership</h1>
          <p className="max-w-md mx-auto">
            Check the legal owner and complete transfer audit trail of any property via RERA, RTC/Survey No, or Algorand ASA ID.
          </p>
        </div>
      </div>

      <div className="container container-sm anim-fade-1 mt-min-40">
        <div className="card shadow-xl">
          <div className="tabs p-4 m-24">
            <button
              className={`tab-btn text-lg py-12 ${tab === 'flat' ? 'active' : ''}`}
              onClick={() => { setTab('flat'); setResult(null); setSearched(false); setInputVal('') }}
            >
              <Building2 size={16} className="inline mr-1" /> Check Flat (RERA / ASA)
            </button>
            <button
              className={`tab-btn text-lg py-12 ${tab === 'land' ? 'active' : ''}`}
              onClick={() => { setTab('land'); setResult(null); setSearched(false); setInputVal('') }}
            >
              <Landmark size={16} className="inline mr-1" /> Check Land (RTC / Survey / ASA)
            </button>
          </div>

          <div className="card-body pt-0 pb-32 px-32">
            <form onSubmit={handleSearch} className="flex gap-12 text-lg">
              <div className="flex-1 input-with-icon">
                <Search size={18} className="icon" />
                <input
                  type="text"
                  className="form-input text-lg py-12 pl-40"
                  placeholder={
                    tab === 'flat'
                      ? 'Enter RERA ID (e.g. PRM/KA/RERA/001) or ASA ID...'
                      : 'Enter RTC No, Survey No, or ASA ID...'
                  }
                  value={inputVal}
                  onChange={(e) => setInputVal(e.target.value)}
                  required
                />
              </div>
              <button type="submit" className="btn btn-primary btn-lg px-32" disabled={loading}>
                {loading ? <div className="spinner border-dark" /> : 'Search Records'}
              </button>
            </form>
          </div>
        </div>

        {searched && (
          <div className="mt-40 anim-fade">
            {result ? (
              <div className="card border-2 border-success-border">
                <div className="bg-success-muted px-32 py-16 flex items-center justify-between border-b border-success-border">
                  <div className="flex items-center gap-12 text-success font-bold text-lg">
                    <CheckCircle size={24} /> Ownership Verified
                  </div>
                  <span className="text-xs text-gray mono">Fetched: {new Date().toLocaleString()}</span>
                </div>

                <div className="card-body p-32">
                  <div className="mb-24">
                    <h3 style={{ fontSize: '1.35rem', marginBottom: 4 }}>{result.property_name}</h3>
                    {result.encumbrance_status && (
                      <span className={`badge ${result.encumbrance_status === 'clear' ? 'badge-success' : 'badge-warning'}`}>
                        Encumbrance: {result.encumbrance_status}
                      </span>
                    )}
                  </div>

                  <div className="grid-2 gap-32">
                    <div>
                      <h4 className="text-gray uppercase text-xs mb-16">Current Title Holder</h4>
                      <div className="bg-surface-2 p-16 rounded-md border border-border">
                        <div className="font-display font-bold text-2xl mb-4">{result.owner_name}</div>
                        {result.owner_pan_masked && (
                          <div className="text-xs text-gray mono mb-8">PAN: {result.owner_pan_masked}</div>
                        )}

                        {result.kyc_verified ? (
                          <div className="flex items-center gap-6 text-sm text-success font-bold mt-8">
                            <ShieldCheck size={14} /> KYC Verified Identity
                          </div>
                        ) : (
                          <div className="flex items-center gap-6 text-sm text-warning font-bold mt-8">
                            <AlertCircle size={14} /> Wallet Not Linked / Unverified
                          </div>
                        )}

                        {result.owner_wallet && (
                          <div className="mt-12 pt-12 border-t border-border">
                            <div className="text-xs text-gray mb-4">Linked Algorand Wallet</div>
                            <a
                              href={explorer.address(result.owner_wallet)}
                              target="_blank"
                              rel="noreferrer"
                              className="mono text-sm text-blue inline-flex items-center gap-4"
                              title={result.owner_wallet}
                            >
                              {`${result.owner_wallet.slice(0, 8)}…${result.owner_wallet.slice(-8)}`}
                              <ExternalLink size={12} />
                            </a>
                          </div>
                        )}
                      </div>
                    </div>

                    <div>
                      <h4 className="text-gray uppercase text-xs mb-16">Property Details</h4>
                      <div className="flex flex-col gap-12">
                        {result.location && (
                          <div className="flex items-start gap-12">
                            <MapPin size={16} className="text-gray mt-4 flex-shrink-0" />
                            <div>
                              <div className="font-bold text-sm">
                                {result.location.locality}{result.location.hobli ? `, ${result.location.hobli} Hobli` : ''}
                              </div>
                              <div className="text-xs text-gray">
                                {result.location.taluk ? `${result.location.taluk}, ` : ''}{result.location.city}, {result.location.state}
                              </div>
                            </div>
                          </div>
                        )}
                        <div className="flex items-start gap-12">
                          <FileText size={16} className="text-gray mt-4 flex-shrink-0" />
                          <div className="text-sm font-bold mono">
                            {result.type === 'flat'
                              ? `RERA: ${result.rera_id}${result.flatno ? ` (Flat ${result.flatno})` : ''}`
                              : `RTC: ${result.rtc_number} · Survey: ${result.survey_no}`}
                          </div>
                        </div>
                        <div className="flex items-start gap-12">
                          <Minimize size={16} className="text-gray mt-4 flex-shrink-0" />
                          <div className="text-sm font-bold">
                            {result.area} {result.area_unit}
                            {result.land_type ? ` (${result.land_type})` : ''}
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="mt-32 p-16 rounded-lg bg-gray-100 border border-border flex items-center justify-between" style={{ gap: 12, flexWrap: 'wrap' }}>
                    <div>
                      <div className="font-bold text-sm mb-4 flex items-center gap-6">
                        <Zap size={14} className="text-primary-dark" /> Blockchain Status
                      </div>
                      {result.token_id ? (
                        <div className="text-xs text-gray">
                          Tokenized as{' '}
                          <a href={explorer.asset(result.token_id)} target="_blank" rel="noreferrer" className="text-blue font-bold">
                            ASA #{result.token_id} <ExternalLink size={10} style={{ display: 'inline' }} />
                          </a>{' '}
                          on Algorand TestNet.
                        </div>
                      ) : (
                        <div className="text-xs text-gray">Property is registered in government records and not yet tokenized on-chain.</div>
                      )}
                    </div>
                    <div className="flex items-center gap-8">
                      {result.status === 'listed' && <span className="badge badge-success">Listed for Sale</span>}
                      {result.status === 'escrow' && <span className="badge badge-warning">Currently in Escrow</span>}
                      {result.status === 'sold' && <span className="badge badge-gray">Sold</span>}
                      {result.listing_id && (
                        <Link to={`/properties/${result.listing_id}`} className="btn btn-outline btn-sm">
                          View Listing
                        </Link>
                      )}
                    </div>
                  </div>

                  {/* Ownership Transfer History */}
                  <div className="mt-24 pt-24 border-t border-border">
                    <h4 className="text-gray uppercase text-xs mb-16 flex items-center gap-6">
                      <History size={14} /> Ownership Transfer History
                    </h4>
                    {!result.history || result.history.length === 0 ? (
                      <p className="text-sm text-gray">No recorded transfers yet.</p>
                    ) : (
                      <div className="flex flex-col gap-8">
                        {result.history.map((h) => (
                          <div key={h.id} className="p-12 rounded-md bg-surface-2 border border-border flex justify-between items-center" style={{ padding: 12, gap: 12, flexWrap: 'wrap' }}>
                            <div>
                              <div className="font-bold text-sm">
                                {h.previous_owner_name
                                  ? `${h.previous_owner_name} → ${h.new_owner_name}`
                                  : `Initial Mint → ${h.new_owner_name}`}
                              </div>
                              <div className="text-xs text-gray mono mt-4">{h.new_owner_wallet}</div>
                            </div>
                            <div className="text-right">
                              <div className="text-xs text-gray">
                                {h.transfer_date ? new Date(h.transfer_date).toLocaleString() : ''}
                              </div>
                              {h.transaction_signature && (
                                h.transaction_signature.startsWith('MINT-') ? (
                                  <span className="text-xs mono text-gray">{h.transaction_signature}</span>
                                ) : (
                                  <a
                                    href={explorer.tx(h.transaction_signature)}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="text-xs text-blue mono inline-flex items-center gap-4"
                                  >
                                    TXN: {h.transaction_signature.slice(0, 12)}… <ExternalLink size={10} />
                                  </a>
                                )
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            ) : (
              <div className="card p-40 text-center border-warning-border">
                <AlertCircle size={48} className="text-warning mx-auto mb-16" />
                <h3 className="mb-8">No Records Found</h3>
                <p className="text-gray">
                  We could not find any official records matching &ldquo;{inputVal}&rdquo;. Verify the {tab === 'flat' ? 'RERA ID or ASA ID' : 'RTC / Survey Number or ASA ID'} and try again.
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
