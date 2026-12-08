import { useParams, useNavigate, Link, Navigate } from 'react-router-dom'
import { useState, useEffect, useRef, useCallback } from 'react'
import {
  Lock, CheckCircle, Zap, Shield, Clock, Building2,
  ArrowLeft, ExternalLink, RefreshCw, XCircle
} from 'lucide-react'
import algosdk from 'algosdk'
import { useWallet } from '../context/useWallet'
import {
  apiFetch, decodeBase64ToUint8Array, explorer,
  formatPrice, uint8ArrayToBase64
} from '../utils/api'
import './Escrow.css'

const ESCROW_STAGES = [
  { id: 'pending', label: 'Escrow Initiated', icon: Shield, desc: 'Buyer request accepted. PyTeal LogicSig contract deployed & opted-in on Algorand.' },
  { id: 'token_locked', label: 'Token Locked', icon: Lock, desc: 'Seller transfers the property ASA into the non-custodial escrow contract.' },
  { id: 'payment_locked', label: 'Payment Locked', icon: Zap, desc: 'Buyer opts-in to the ASA and locks ALGO consideration into the escrow contract.' },
  { id: 'settled', label: 'Atomic Swap & Fiat UTR', icon: CheckCircle, desc: 'Atomic swap executed! Buyer uploads off-chain UTR reference for seller verification.' },
  { id: 'completely_settled', label: 'Fully Settled', icon: CheckCircle, desc: 'Seller verified off-chain payment. Buyer ASA is unfrozen with full transfer rights.' },
]

export default function Escrow() {
  const { id } = useParams()
  const { wallet, isConnected, peraWallet, refreshWallet } = useWallet()
  const navigate = useNavigate()

  const [escrow, setEscrow] = useState(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [statusBanner, setStatusBanner] = useState('')
  const [utrNumber, setUtrNumber] = useState('')
  const actionRunning = useRef(false)

  const fetchEscrow = useCallback(async () => {
    if (!id) return
    setLoading(true)
    try {
      const { ok, data } = await apiFetch(`/api/escrow/detail/${id}`)
      if (ok && data.success) {
        setEscrow(data.data)
      }
    } catch (err) {
      console.error(err)
    } finally {
      setLoading(false)
    }
  }, [id])

  useEffect(() => {
    fetchEscrow()
  }, [fetchEscrow])

  if (!isConnected) return <Navigate to="/" replace />
  if (loading && !escrow) {
    return (
      <div className="container" style={{ padding: '80px 24px', textAlign: 'center' }}>
        <div className="spinner spinner-lg" style={{ margin: '0 auto' }} />
      </div>
    )
  }

  if (!escrow) {
    return (
      <div className="container" style={{ padding: '80px 24px', textAlign: 'center' }}>
        <h2>Escrow not found</h2>
        <Link to="/activity" className="btn btn-primary" style={{ marginTop: 16 }}>Go to Activity</Link>
      </div>
    )
  }

  const isBuyer = wallet?.address === escrow.buyer_wallet
  const isSeller = wallet?.address === escrow.seller_wallet
  const tokenId = escrow.token_id ?? escrow.asset_id
  const isCancelled = escrow.status === 'cancelled'
  const isSwapped = escrow.status === 'settled' || escrow.status === 'completely_settled'
  const isFinalStage = escrow.status === 'completely_settled'
  const isExpired = escrow.expires_at ? new Date() > new Date(escrow.expires_at) : false

  const isStageDone = (sid) => {
    if (sid === 'pending') return true
    if (sid === 'token_locked') return Boolean(escrow.token_locked) || isSwapped
    if (sid === 'payment_locked') return Boolean(escrow.payment_locked) || isSwapped
    if (sid === 'settled') return isSwapped
    if (sid === 'completely_settled') return isFinalStage
    return false
  }

  const isStageActive = (sid) => {
    if (isCancelled || isFinalStage) return false
    if (sid === 'token_locked') return !escrow.token_locked && !isSwapped
    if (sid === 'payment_locked') return !escrow.payment_locked && !isSwapped
    if (sid === 'settled') return escrow.status === 'settled'
    return false
  }

  const handleLockAction = async (type) => {
    if (actionRunning.current) return
    actionRunning.current = true
    setBusy(true)
    setStatusBanner('')
    try {
      if (type === 'token') {
        const { ok, data } = await apiFetch(`/api/escrow/build-lock-token-tx/${id}`)
        if (!ok || !data.success) throw new Error(data.error)

        const txn = algosdk.decodeUnsignedTransaction(decodeBase64ToUint8Array(data.data))
        const signedTxnGroup = await peraWallet.signTransaction([[{ txn, signers: [wallet.address] }]])
        const signedBytes = Array.isArray(signedTxnGroup) ? signedTxnGroup[0] : signedTxnGroup
        const signedB64 = uint8ArrayToBase64(signedBytes)

        const { ok: subOk, data: subData } = await apiFetch('/api/escrow/submit-signed-lock', {
          method: 'POST',
          body: JSON.stringify({ escrow_id: id, signed_b64: signedB64, lock_type: 'token' }),
        })
        if (!subOk || !subData.success) throw new Error(subData.error)
        setStatusBanner(
          subData.data?.settled
            ? 'Token locked & atomic swap executed on Algorand!'
            : 'Property token locked in escrow!'
        )
      } else {
        const { ok, data } = await apiFetch(`/api/escrow/build-lock-payment-tx/${id}`)
        if (!ok || !data.success) throw new Error(data.error)

        const txnArray = data.data.map((b64Str) =>
          algosdk.decodeUnsignedTransaction(decodeBase64ToUint8Array(b64Str))
        )
        const signParam = txnArray.map((txn) => ({ txn, signers: [wallet.address] }))
        const signedTxnGroup = await peraWallet.signTransaction([signParam])

        let totalLength = 0
        signedTxnGroup.forEach((arr) => { totalLength += arr.byteLength })
        const combinedBytes = new Uint8Array(totalLength)
        let offset = 0
        signedTxnGroup.forEach((arr) => {
          combinedBytes.set(arr, offset)
          offset += arr.byteLength
        })
        const signedB64 = uint8ArrayToBase64(combinedBytes)

        const { ok: subOk, data: subData } = await apiFetch('/api/escrow/submit-signed-lock', {
          method: 'POST',
          body: JSON.stringify({ escrow_id: id, signed_b64: signedB64, lock_type: 'payment' }),
        })
        if (!subOk || !subData.success) throw new Error(subData.error)
        setStatusBanner(
          subData.data?.settled
            ? 'Payment locked & atomic swap executed on Algorand!'
            : 'ALGO payment locked in escrow!'
        )
      }
      await fetchEscrow()
      await refreshWallet()
    } catch (e) {
      if (e?.data?.type === 'CONNECT_MODAL_CLOSED' || e?.message?.includes('Another transaction in progress')) {
        alert("Wallet signature error. If Pera Wallet is stuck with 'Another transaction in progress', reconnect Pera and retry.")
      } else {
        alert('Error processing lock: ' + (e.message || e))
      }
    } finally {
      setBusy(false)
      actionRunning.current = false
    }
  }

  const uploadUtr = async () => {
    if (!utrNumber.trim()) return alert('Please enter UTR number')
    setBusy(true)
    try {
      const { ok, data } = await apiFetch('/api/escrow/upload-utr', {
        method: 'POST',
        body: JSON.stringify({ escrow_id: id, utr_number: utrNumber.trim(), caller_wallet: wallet.address }),
      })
      if (!ok || !data.success) throw new Error(data.error)
      setStatusBanner('UTR uploaded! Waiting for seller confirmation.')
      await fetchEscrow()
    } catch (e) {
      alert('Error: ' + e.message)
    } finally {
      setBusy(false)
    }
  }

  const approveUtr = async () => {
    setBusy(true)
    try {
      const { ok, data } = await apiFetch('/api/escrow/settle-offchain', {
        method: 'POST',
        body: JSON.stringify({ escrow_id: id, caller_wallet: wallet.address }),
      })
      if (!ok || !data.success) throw new Error(data.error)
      setStatusBanner('UTR verified! Property token unfrozen in buyer wallet.')
      await fetchEscrow()
      await refreshWallet()
    } catch (e) {
      alert('Error: ' + e.message)
    } finally {
      setBusy(false)
    }
  }

  const handleExpireEscrow = async () => {
    if (!window.confirm('Buyer defaulted past expiry? This claws back the frozen ASA to your wallet.')) return
    setBusy(true)
    try {
      const { ok, data } = await apiFetch('/api/escrow/expire', {
        method: 'POST',
        body: JSON.stringify({ escrow_id: id, caller_wallet: wallet.address }),
      })
      if (!ok || !data.success) throw new Error(data.error)
      alert('Escrow expired due to default. Your ASA has been clawed back and unfrozen!')
      await fetchEscrow()
      await refreshWallet()
    } catch (e) {
      alert('Expiration failed: ' + e.message)
    } finally {
      setBusy(false)
    }
  }

  const handleCancelEscrow = async () => {
    if (!window.confirm('Cancel this pending escrow and relist the property?')) return
    setBusy(true)
    try {
      const { ok, data } = await apiFetch('/api/escrow/cancel', {
        method: 'POST',
        body: JSON.stringify({ escrow_id: id, caller_wallet: wallet.address }),
      })
      if (!ok || !data.success) throw new Error(data.error)
      navigate('/activity?tab=escrow')
    } catch (e) {
      alert('Cancellation failed: ' + e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="escrow-page">
      <div className="container">
        <div className="escrow-breadcrumb">
          <Link to="/activity?tab=escrow" className="btn btn-ghost btn-sm"><ArrowLeft size={14} /> Back to Activity</Link>
          <span className="breadcrumb-sep">/</span>
          <span className="breadcrumb-cur">Escrow #{escrow.id.slice(-6).toUpperCase()}</span>
        </div>

        <div className="escrow-page-header animate-fade">
          <div>
            <h1>Escrow Tracker</h1>
            <p>Non-custodial PyTeal atomic escrow contract on Algorand TestNet</p>
          </div>
          <a
            href={explorer.address(escrow.escrow_address)}
            target="_blank"
            rel="noreferrer"
            className="escrow-id-chip"
            title="Inspect contract address on Algorand TestNet Explorer"
          >
            <Zap size={13} />
            {escrow.escrow_address}
            <ExternalLink size={12} />
          </a>
        </div>

        {statusBanner && (
          <div className="alert alert-success mb-24">
            <CheckCircle size={16} /> {statusBanner}
          </div>
        )}

        {isCancelled && (
          <div className="alert alert-error mb-24">
            <XCircle size={16} /> This escrow was cancelled / clawed back. Property listing has been reverted to the seller.
          </div>
        )}

        <div className="escrow-layout">
          <div className="escrow-main">
            <div className="escrow-timeline card animate-fade">
              <div className="card-body">
                <div className="flex justify-between items-center mb-16">
                  <h3 style={{ margin: 0 }}>Transaction Lifecycle</h3>
                  {escrow.status === 'pending' && !escrow.token_locked && !escrow.payment_locked && (isBuyer || isSeller) && (
                    <button
                      className="btn btn-danger btn-sm"
                      onClick={handleCancelEscrow}
                      disabled={busy}
                    >
                      Cancel Escrow
                    </button>
                  )}
                </div>

                <div className="et-stages">
                  {ESCROW_STAGES.map((stage, i) => {
                    const { id: sid, label, desc } = stage
                    const StageIcon = stage.icon
                    const done = !isCancelled && isStageDone(sid)
                    const active = !done && isStageActive(sid)
                    return (
                      <div key={sid} className={`et-stage ${done ? 'done' : ''} ${active ? 'active' : ''}`}>
                        <div className="et-stage-left">
                          <div className="et-dot">
                            {done ? <CheckCircle size={16} /> : <StageIcon size={16} />}
                          </div>
                          {i < ESCROW_STAGES.length - 1 && (
                            <div className={`et-vline ${done ? 'done' : ''}`} />
                          )}
                        </div>
                        <div className="et-stage-content">
                          <div className="et-stage-header">
                            <span className="et-stage-label">{label}</span>
                            {done && <span className="badge badge-success">Complete</span>}
                            {active && <span className="badge badge-warning">Action Ready</span>}
                          </div>
                          <p className="et-stage-desc">{desc}</p>

                          {active && (
                            <div className="et-actions">
                              {sid === 'token_locked' && (
                                <button
                                  className={`btn btn-sm ${isSeller ? 'btn-primary' : 'btn-outline'}`}
                                  onClick={() => handleLockAction('token')}
                                  disabled={busy || !isSeller}
                                  id="btn-lock-token"
                                >
                                  {busy ? <><div className="spinner" style={{ width: 14, height: 14 }} /> Locking…</>
                                    : !isSeller ? <><Lock size={13} /> Waiting for Seller to Lock ASA…</>
                                    : <><Lock size={13} /> Lock Property Token (ASA #{tokenId})</>}
                                </button>
                              )}

                              {sid === 'payment_locked' && (
                                <button
                                  className={`btn btn-sm ${isBuyer ? 'btn-primary' : 'btn-outline'}`}
                                  onClick={() => handleLockAction('payment')}
                                  disabled={busy || !isBuyer}
                                  id="btn-lock-payment"
                                >
                                  {busy ? <><div className="spinner" style={{ width: 14, height: 14 }} /> Processing…</>
                                    : !isBuyer ? <><Zap size={13} /> Waiting for Buyer Payment…</>
                                    : <><Zap size={13} /> Lock Payment ({formatPrice(escrow.amount)})</>}
                                </button>
                              )}

                              {sid === 'settled' && (
                                <div style={{ marginTop: 12 }}>
                                  {isBuyer && !escrow.utr_number && (
                                    <div className="flex gap-8">
                                      <input
                                        type="text"
                                        className="form-input"
                                        placeholder="Enter Bank UTR Reference Number"
                                        value={utrNumber}
                                        onChange={(e) => setUtrNumber(e.target.value)}
                                      />
                                      <button className="btn btn-primary" onClick={uploadUtr} disabled={busy}>
                                        Submit UTR
                                      </button>
                                    </div>
                                  )}
                                  {isSeller && !escrow.utr_number && (
                                    <div className="flex gap-8 items-center" style={{ flexWrap: 'wrap' }}>
                                      <p className="text-gray text-sm">
                                        {escrow.expires_at
                                          ? `Deadline: ${new Date(escrow.expires_at).toLocaleString()}. Waiting for buyer UTR…`
                                          : 'Waiting for buyer UTR…'}
                                      </p>
                                      {isExpired && (
                                        <button
                                          className="btn btn-danger btn-sm"
                                          onClick={handleExpireEscrow}
                                          disabled={busy}
                                        >
                                          Clawback Asset
                                        </button>
                                      )}
                                    </div>
                                  )}
                                  {escrow.utr_number && isBuyer && (
                                    <p className="text-success text-sm font-bold">
                                      UTR Submitted: {escrow.utr_number}. Waiting for seller approval…
                                    </p>
                                  )}
                                  {escrow.utr_number && isSeller && (
                                    <div className="flex gap-8 items-center" style={{ flexWrap: 'wrap' }}>
                                      <span className="font-bold">UTR: {escrow.utr_number}</span>
                                      <button className="btn btn-primary btn-sm" onClick={approveUtr} disabled={busy}>
                                        Approve Payment &amp; Release Token
                                      </button>
                                      {isExpired && (
                                        <button
                                          className="btn btn-danger btn-sm"
                                          onClick={handleExpireEscrow}
                                          disabled={busy}
                                        >
                                          Clawback Asset
                                        </button>
                                      )}
                                    </div>
                                  )}
                                </div>
                              )}
                            </div>
                          )}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            </div>

            <div className="escrow-log card animate-fade" style={{ marginTop: 20 }}>
              <div className="card-body">
                <div className="flex items-center justify-between" style={{ marginBottom: 14 }}>
                  <h3>Blockchain Log</h3>
                  <button className="btn btn-ghost btn-sm" onClick={fetchEscrow} disabled={loading}>
                    <RefreshCw size={13} /> Refresh
                  </button>
                </div>
                <div className="log-entries">
                  <LogEntry
                    time={new Date(escrow.created_at).toLocaleString()}
                    txn="Contract Deployed"
                    event="PyTeal LogicSig escrow funded & opted into ASA"
                    type="info"
                  />
                  {escrow.token_locked ? (
                    <LogEntry
                      time={new Date(escrow.updated_at).toLocaleString()}
                      txn={escrow.lock_token_txid || 'Algorand'}
                      event={`Property token (ASA #${tokenId}) locked in escrow`}
                      type="success"
                    />
                  ) : !isCancelled && (
                    <LogEntry time="Pending" txn="Pending" event="Waiting for seller to lock token…" type="pending" />
                  )}
                  {escrow.payment_locked ? (
                    <LogEntry
                      time={new Date(escrow.updated_at).toLocaleString()}
                      txn={escrow.lock_payment_txid || 'Algorand'}
                      event={`Payment of ${formatPrice(escrow.amount)} locked by buyer`}
                      type="success"
                    />
                  ) : !isCancelled && (
                    <LogEntry time="Pending" txn="Pending" event="Waiting for buyer ALGO payment…" type="pending" />
                  )}
                  {isSwapped && (
                    <LogEntry
                      time={new Date(escrow.updated_at).toLocaleString()}
                      txn={escrow.settle_txid || 'Algorand'}
                      event="Atomic swap settled: ASA transferred to buyer & ALGO sent to seller"
                      type="success"
                    />
                  )}
                  {escrow.utr_number && (
                    <LogEntry
                      time={escrow.utr_uploaded_at ? new Date(escrow.utr_uploaded_at).toLocaleString() : 'Uploaded'}
                      txn="Off-chain"
                      event={`UTR ${escrow.utr_number} submitted`}
                      type="success"
                    />
                  )}
                  {isFinalStage && (
                    <LogEntry
                      time={new Date(escrow.updated_at).toLocaleString()}
                      txn={escrow.offchain_txid || 'Algorand'}
                      event="Property token unfrozen — full transfer rights granted"
                      type="success"
                    />
                  )}
                </div>
              </div>
            </div>
          </div>

          <div className="escrow-side">
            <div className="card animate-fade">
              <div className="card-body">
                <h4 style={{ marginBottom: 14 }}><Building2 size={15} /> Property</h4>
                <div className="escrow-prop-img">
                  <span>{escrow.property_title?.toLowerCase().includes('land') ? '🌾' : '🏢'}</span>
                </div>
                <div className="escrow-prop-name">{escrow.property_title}</div>
                <div className="escrow-prop-price">{formatPrice(escrow.amount)}</div>
                {escrow.property_id && (
                  <Link to={`/properties/${escrow.property_id}`} className="btn btn-outline btn-sm w-full" style={{ marginTop: 12 }}>
                    View Property <ExternalLink size={12} />
                  </Link>
                )}
              </div>
            </div>

            <div className="card animate-fade" style={{ marginTop: 16 }}>
              <div className="card-body">
                <h4 style={{ marginBottom: 14 }}>Parties</h4>
                <div className="party-row" style={{ overflow: 'hidden' }}>
                  <div className="party-role">Buyer</div>
                  <div className="party-info">
                    <div className="avatar avatar-sm">B</div>
                    <div style={{ overflow: 'hidden' }}>
                      <div className="party-name mono text-xs" style={{ whiteSpace: 'nowrap', textOverflow: 'ellipsis' }}>
                        {escrow.buyer_wallet}
                      </div>
                      <div className="party-status"><CheckCircle size={10} color="var(--clr-success)" /> KYC Verified</div>
                    </div>
                  </div>
                </div>
                <div className="divider my-16" />
                <div className="party-row" style={{ overflow: 'hidden' }}>
                  <div className="party-role">Seller</div>
                  <div className="party-info">
                    <div className="avatar avatar-sm">S</div>
                    <div style={{ overflow: 'hidden' }}>
                      <div className="party-name mono text-xs" style={{ whiteSpace: 'nowrap', textOverflow: 'ellipsis' }}>
                        {escrow.seller_wallet}
                      </div>
                      <div className="party-status"><CheckCircle size={10} color="var(--clr-success)" /> KYC Verified</div>
                    </div>
                  </div>
                </div>
              </div>
            </div>

            <div className="card animate-fade" style={{ marginTop: 16 }}>
              <div className="card-body">
                <h4 style={{ marginBottom: 14 }}>Escrow Details</h4>
                <div className="esc-detail-rows">
                  <div className="esc-row"><span>Amount</span><strong>{formatPrice(escrow.amount)}</strong></div>
                  <div className="esc-row">
                    <span>ASA Token</span>
                    <a href={explorer.asset(tokenId)} target="_blank" rel="noreferrer" className="text-blue font-bold">
                      #{tokenId}
                    </a>
                  </div>
                  <div className="esc-row">
                    <span>Token Locked</span>
                    <span className={escrow.token_locked ? 'ok' : 'pending-txt'}>{escrow.token_locked ? '✓ Yes' : 'Pending'}</span>
                  </div>
                  <div className="esc-row">
                    <span>Payment Locked</span>
                    <span className={escrow.payment_locked ? 'ok' : 'pending-txt'}>{escrow.payment_locked ? '✓ Yes' : 'Pending'}</span>
                  </div>
                  <div className="esc-row"><span>Created</span><span>{new Date(escrow.created_at).toLocaleDateString()}</span></div>
                  <div className="esc-row"><span>Updated</span><span>{new Date(escrow.updated_at).toLocaleDateString()}</span></div>
                </div>
              </div>
            </div>

            <div className="escrow-security animate-fade">
              <Shield size={14} />
              <p>Funds and tokens are held in a non-custodial Algorand PyTeal LogicSig contract. Neither party nor EZTARA can redirect funds outside the atomic swap rules.</p>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

function LogEntry({ time, txn, event, type }) {
  const isRealTxid = txn && txn.length > 20 && !txn.includes(' ')
  return (
    <div className="log-entry">
      <div className={`log-dot ${type}`} />
      <div className="log-content">
        <div className="log-event">{event}</div>
        <div className="log-meta">
          <Clock size={10} /> {time}
          {txn !== 'Pending' && (
            isRealTxid ? (
              <a
                href={explorer.tx(txn)}
                target="_blank"
                rel="noreferrer"
                className="mono text-blue inline-flex items-center gap-4"
                style={{ fontSize: '0.72rem' }}
              >
                · TXN: {txn.slice(0, 12)}… <ExternalLink size={10} />
              </a>
            ) : (
              <span className="mono" style={{ fontSize: '0.72rem' }}> · {txn}</span>
            )
          )}
        </div>
      </div>
    </div>
  )
}
