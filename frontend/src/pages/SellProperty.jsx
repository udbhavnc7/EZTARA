import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  ShieldCheck, CheckCircle, Upload, Building2, Landmark,
  Info, Zap, RefreshCw, ExternalLink
} from 'lucide-react'
import algosdk from 'algosdk'
import { useWallet } from '../context/WalletContext'
import {
  apiFetch, decodeBase64ToUint8Array, explorer,
  formatPrice, uint8ArrayToBase64
} from '../utils/api'
import './SellProperty.css'

export default function SellProperty() {
  const { wallet, peraWallet } = useWallet()
  const navigate = useNavigate()

  const [tab, setTab] = useState('flat') // 'flat' | 'land' | 'resell'
  const [step, setStep] = useState(1) // 1: form, 2: preview, 3: success
  const [submitting, setSubmitting] = useState(false)
  const [progressMsg, setProgressMsg] = useState('')
  const [errorMsg, setErrorMsg] = useState('')

  const [tokenResult, setTokenResult] = useState(null)
  const [verifiedData, setVerifiedData] = useState(null)

  const [flatForm, setFlatForm] = useState({ reraId: '', price: '', expiryDays: 7 })
  const [selectedFlats, setSelectedFlats] = useState([])
  const [landForm, setLandForm] = useState({ surveyNo: '', price: '', expiryDays: 7 })

  const [docFile, setDocFile] = useState(null)
  const [uploadedDoc, setUploadedDoc] = useState(null)
  const [uploadingDoc, setUploadingDoc] = useState(false)

  // Resale portfolio state
  const [portfolio, setPortfolio] = useState([])
  const [portfolioLoading, setPortfolioLoading] = useState(false)
  const [resellForm, setResellForm] = useState({ targetKey: '', price: '', expiryDays: 7 })

  useEffect(() => {
    if (tab === 'resell' && wallet?.address) {
      setPortfolioLoading(true)
      apiFetch(`/api/portfolio/${wallet.address}`)
        .then(({ ok, data }) => {
          if (ok && data.success) {
            const listable = (data.data || []).filter((item) => !item.active_listing_status)
            setPortfolio(listable)
            if (listable.length && !resellForm.targetKey) {
              const firstKey = listable[0].flat_id || listable[0].rtc_number
              setResellForm((f) => ({ ...f, targetKey: firstKey }))
            }
          }
        })
        .catch(console.error)
        .finally(() => setPortfolioLoading(false))
    }
  }, [tab, wallet?.address, resellForm.targetKey])

  const handleDocUpload = async (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    setDocFile(file)
    setErrorMsg('')
    setUploadingDoc(true)
    try {
      const fd = new FormData()
      fd.append('file', file)
      const { ok, data } = await apiFetch('/api/upload-doc', {
        method: 'POST',
        body: fd,
      })
      if (ok && data.success) {
        setUploadedDoc(data.data)
      } else {
        setUploadedDoc(null)
        setErrorMsg(data.error || 'Document IPFS upload failed (you can still proceed without attachment).')
      }
    } catch {
      setErrorMsg('Document upload failed.')
    } finally {
      setUploadingDoc(false)
    }
  }

  const handleVerify = async (e) => {
    e.preventDefault()
    setErrorMsg('')
    setSubmitting(true)
    try {
      const isFlat = tab === 'flat'
      const payload = {
        property_type: isFlat ? 'flat' : 'land',
        identifier: isFlat ? flatForm.reraId.trim() : landForm.surveyNo.trim(),
        seller_wallet: wallet?.address || '',
      }
      const { ok, data } = await apiFetch('/api/verify', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      if (!ok || !data.success) {
        throw new Error(data.error || 'Verification failed')
      }
      setVerifiedData(data.data)
      if (isFlat && Array.isArray(data.data.available_flats)) {
        setSelectedFlats(data.data.available_flats)
      }
      setStep(2)
    } catch (error) {
      setErrorMsg(error.message)
    } finally {
      setSubmitting(false)
    }
  }

  const toggleFlat = (flatNo) => {
    setSelectedFlats((prev) =>
      prev.includes(flatNo) ? prev.filter((x) => x !== flatNo) : [...prev, flatNo]
    )
  }

  const handleConfirm = async () => {
    setErrorMsg('')
    setSubmitting(true)
    setProgressMsg('Pinning ARC-3 metadata to IPFS & creating ASA(s) on Algorand TestNet...')
    try {
      if (!wallet) throw new Error('Please connect a wallet first.')
      const isFlat = tab === 'flat'
      if (isFlat && selectedFlats.length === 0) {
        throw new Error('Select at least one flat unit to tokenize.')
      }

      const payload = {
        property_type: isFlat ? 'flat' : 'land',
        identifier: isFlat ? flatForm.reraId.trim() : landForm.surveyNo.trim(),
        rera_id: isFlat ? flatForm.reraId.trim() : '',
        seller_wallet: wallet.address,
        price: isFlat ? flatForm.price : landForm.price,
        expiry_days: isFlat ? flatForm.expiryDays : landForm.expiryDays,
        doc_url: uploadedDoc?.ipfs_url || '',
        ...(isFlat ? { flat_numbers: selectedFlats } : {}),
      }

      const { ok: initOk, data: initData } = await apiFetch('/api/tokenise', {
        method: 'POST',
        body: JSON.stringify(payload),
      })
      if (!initOk || !initData.success) {
        throw new Error(initData.error || 'Tokenisation failed')
      }

      const unitCount = initData.data.no_of_flats || 1
      setProgressMsg(`${unitCount} ASA(s) created. Please sign opt-in transaction(s) in Pera Wallet...`)

      const txnArray = initData.data.unsigned_txns.map((b64Str) =>
        algosdk.decodeUnsignedTransaction(decodeBase64ToUint8Array(b64Str))
      )
      const signParam = txnArray.map((txn) => [{ txn, signers: [wallet.address] }])
      const signedTxnGroup = await peraWallet.signTransaction(signParam)
      const signedTxnsB64 = signedTxnGroup.map(uint8ArrayToBase64)

      setProgressMsg('Transferring ASA(s) to your wallet and saving listing...')
      const completePayload = {
        property_type: payload.property_type,
        seller_wallet: wallet.address,
        signed_txns: signedTxnsB64,
        asset_ids: initData.data.assets.map((a) => a.asset_id),
        rera_id: initData.data.rera_id || '',
        rtc_number: initData.data.rtc_number || '',
        ipfs_hash: initData.data.ipfs_hash || '',
        doc_url: initData.data.doc_url || '',
        flat_numbers: initData.data.flat_numbers || [],
        price: payload.price,
        expiry_days: payload.expiry_days,
      }

      const { ok: compOk, data: compData } = await apiFetch('/api/tokenise-complete', {
        method: 'POST',
        body: JSON.stringify(completePayload),
      })
      if (!compOk || !compData.success) {
        throw new Error(compData.error || 'Failed to complete tokenisation')
      }

      setTokenResult(initData.data)
      setStep(3)
    } catch (error) {
      if (error?.data?.type === 'CONNECT_MODAL_CLOSED' || error?.message?.includes('Another transaction in progress')) {
        setErrorMsg('Wallet signature cancelled or pending. Open Pera Wallet to sign and try again.')
      } else {
        setErrorMsg(error.message || 'Error tokenising asset')
      }
    } finally {
      setSubmitting(false)
      setProgressMsg('')
    }
  }

  const handleResellSubmit = async (e) => {
    e.preventDefault()
    setErrorMsg('')
    const selected = portfolio.find(
      (item) => (item.flat_id || item.rtc_number) === resellForm.targetKey
    )
    if (!selected) {
      setErrorMsg('Select a property from your portfolio.')
      return
    }
    setSubmitting(true)
    try {
      const { ok, data } = await apiFetch('/api/relist-property', {
        method: 'POST',
        body: JSON.stringify({
          property_type: selected.property_type,
          flat_id: selected.flat_id || '',
          rtc_number: selected.rtc_number || '',
          seller_wallet: wallet.address,
          price: resellForm.price,
          expiry_days: resellForm.expiryDays,
        }),
      })
      if (!ok || !data.success) {
        throw new Error(data.error || 'Failed to list property for resale')
      }
      setTokenResult({
        ipfs_hash: selected.ipfs_hash || '',
        ipfs_url: selected.ipfs_hash ? explorer.ipfs(selected.ipfs_hash) : '',
        no_of_flats: 1,
        assets: [{ asset_id: selected.token_id }],
      })
      setStep(3)
    } catch (err) {
      setErrorMsg(err.message)
    } finally {
      setSubmitting(false)
    }
  }

  const resetTab = (nextTab) => {
    setTab(nextTab)
    setStep(1)
    setErrorMsg('')
    setVerifiedData(null)
    setTokenResult(null)
  }

  return (
    <div className="sell-page pb-80">
      <div className="mk-header">
        <div className="container text-center anim-fade">
          <h1>Sell Property</h1>
          <p>List your flat or land on Tock-IT. Verified via Govt. records and minted on Algorand.</p>
        </div>
      </div>

      <div className="container container-sm anim-fade-1 mt-min-40">
        {step === 1 && (
          <div className="card shadow-xl">
            <div className="tabs p-4 m-24">
              <button
                className={`tab-btn text-lg py-12 ${tab === 'flat' ? 'active' : ''}`}
                onClick={() => resetTab('flat')}
              >
                <Building2 size={16} className="inline mr-1" /> Sell Flat (RERA)
              </button>
              <button
                className={`tab-btn text-lg py-12 ${tab === 'land' ? 'active' : ''}`}
                onClick={() => resetTab('land')}
              >
                <Landmark size={16} className="inline mr-1" /> Sell Land (RTC)
              </button>
              <button
                className={`tab-btn text-lg py-12 ${tab === 'resell' ? 'active' : ''}`}
                onClick={() => resetTab('resell')}
              >
                <RefreshCw size={16} className="inline mr-1" /> Resell Owned
              </button>
            </div>

            <div className="card-body pt-0 pb-32 px-32">
              {errorMsg && (
                <div className="alert alert-error mb-24">{errorMsg}</div>
              )}

              {tab === 'resell' ? (
                portfolioLoading ? (
                  <div className="text-center p-24"><div className="spinner" style={{ margin: '0 auto' }} /></div>
                ) : portfolio.length === 0 ? (
                  <div className="text-center p-24">
                    <p className="text-gray mb-16">
                      You have no unlisted tokenized properties in your wallet portfolio yet.
                    </p>
                    <button className="btn btn-outline" onClick={() => resetTab('flat')}>
                      Mint New RERA / RTC Property
                    </button>
                  </div>
                ) : (
                  <form onSubmit={handleResellSubmit}>
                    <div className="form-group mb-16">
                      <label className="form-label">Select Owned Property <span>*</span></label>
                      <select
                        className="form-input form-select"
                        value={resellForm.targetKey}
                        onChange={(e) => setResellForm({ ...resellForm, targetKey: e.target.value })}
                      >
                        {portfolio.map((item) => {
                          const key = item.flat_id || item.rtc_number
                          return (
                            <option key={key} value={key}>
                              {item.property_name} (ASA #{item.token_id})
                            </option>
                          )
                        })}
                      </select>
                    </div>
                    <div className="grid-2 mb-24">
                      <div className="form-group">
                        <label className="form-label">Asking Price (ALGO) <span>*</span></label>
                        <input
                          required
                          type="number"
                          step="0.0001"
                          min="0.0001"
                          className="form-input text-lg"
                          placeholder="e.g. 5"
                          value={resellForm.price}
                          onChange={(e) => setResellForm({ ...resellForm, price: e.target.value })}
                        />
                      </div>
                      <div className="form-group">
                        <label className="form-label">Fiat Payment Expiry (Days) <span>*</span></label>
                        <input
                          required
                          type="number"
                          className="form-input"
                          value={resellForm.expiryDays}
                          onChange={(e) => setResellForm({ ...resellForm, expiryDays: e.target.value })}
                          min="1"
                          max="90"
                        />
                      </div>
                    </div>
                    <button type="submit" className="btn btn-primary btn-lg w-full justify-center text-lg" disabled={submitting}>
                      {submitting ? <div className="spinner border-dark" /> : <><Zap size={18} /> List Property on Marketplace</>}
                    </button>
                  </form>
                )
              ) : (
                <form onSubmit={handleVerify}>
                  {tab === 'flat' ? (
                    <>
                      <div className="form-group mb-16">
                        <label className="form-label">RERA Registration ID <span>*</span></label>
                        <input
                          required
                          type="text"
                          className="form-input"
                          placeholder="e.g. PRM/KA/RERA/001"
                          value={flatForm.reraId}
                          onChange={(e) => setFlatForm({ ...flatForm, reraId: e.target.value })}
                        />
                      </div>
                      <div className="grid-2 mb-24">
                        <div className="form-group">
                          <label className="form-label">Asking Price (ALGO) <span>*</span></label>
                          <input
                            required
                            type="number"
                            step="0.0001"
                            min="0.0001"
                            className="form-input text-lg"
                            placeholder="e.g. 2.5"
                            value={flatForm.price}
                            onChange={(e) => setFlatForm({ ...flatForm, price: e.target.value })}
                          />
                        </div>
                        <div className="form-group">
                          <label className="form-label">Fiat Payment Expiry (Days) <span>*</span></label>
                          <input
                            required
                            type="number"
                            className="form-input"
                            value={flatForm.expiryDays}
                            onChange={(e) => setFlatForm({ ...flatForm, expiryDays: e.target.value })}
                            min="1"
                            max="90"
                          />
                        </div>
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="form-group mb-16">
                        <label className="form-label">RTC Number or Survey Number <span>*</span></label>
                        <input
                          required
                          type="text"
                          className="form-input"
                          placeholder="e.g. RTC/KA/BLR/001 or SRV/BLR/2024/101"
                          value={landForm.surveyNo}
                          onChange={(e) => setLandForm({ ...landForm, surveyNo: e.target.value })}
                        />
                      </div>
                      <div className="grid-2 mb-24">
                        <div className="form-group">
                          <label className="form-label">Asking Price (ALGO) <span>*</span></label>
                          <input
                            required
                            type="number"
                            step="0.0001"
                            min="0.0001"
                            className="form-input text-lg"
                            placeholder="e.g. 3.0"
                            value={landForm.price}
                            onChange={(e) => setLandForm({ ...landForm, price: e.target.value })}
                          />
                        </div>
                        <div className="form-group">
                          <label className="form-label">Fiat Payment Expiry (Days) <span>*</span></label>
                          <input
                            required
                            type="number"
                            className="form-input"
                            value={landForm.expiryDays}
                            onChange={(e) => setLandForm({ ...landForm, expiryDays: e.target.value })}
                            min="1"
                            max="90"
                          />
                        </div>
                      </div>
                    </>
                  )}

                  <div className="form-group mb-24">
                    <label className="form-label">Upload Ownership Document (Pins to IPFS via Pinata)</label>
                    <label className={`upload-zone ${uploadedDoc ? 'filled' : ''}`}>
                      <input
                        type="file"
                        accept=".pdf,.png,.jpg,.jpeg"
                        style={{ display: 'none' }}
                        onChange={handleDocUpload}
                      />
                      <Upload size={18} />
                      {uploadingDoc ? (
                        <span>Pinning document to IPFS…</span>
                      ) : uploadedDoc ? (
                        <span>Pinned: {docFile?.name} (CID: {uploadedDoc.ipfs_hash.slice(0, 10)}…)</span>
                      ) : (
                        <span>Click to attach PDF or image deed (optional)</span>
                      )}
                    </label>
                  </div>

                  <div className="alert alert-info mb-24">
                    <Info size={16} />
                    We verify your ownership against RERA / RTC government records using your KYC PAN ({wallet?.name || 'Verified User'}).
                  </div>

                  <button type="submit" className="btn btn-primary btn-lg w-full justify-center text-lg" disabled={submitting || uploadingDoc}>
                    {submitting ? <div className="spinner border-dark" /> : <><ShieldCheck size={18} /> Verify &amp; Preview Listing</>}
                  </button>
                </form>
              )}
            </div>
          </div>
        )}

        {step === 2 && verifiedData && (
          <div className="card shadow-xl p-32 anim-fade">
            <div className="text-center mb-24">
              <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-success-muted text-success mb-16">
                <CheckCircle size={32} />
              </div>
              <h2>Ownership Verified Successfully</h2>
              <p className="text-gray">Review the fetched government record details before tokenizing.</p>
            </div>

            {errorMsg && (
              <div className="alert alert-error mb-24">{errorMsg}</div>
            )}

            <div className="bg-surface-2 p-24 rounded-lg border border-border mb-24">
              <div className="grid-2 gap-16 text-sm mb-16">
                <div>
                  <div className="text-gray uppercase text-xs font-bold mb-4">Location</div>
                  <div className="font-bold">
                    {verifiedData.location_village}, {verifiedData.location_taluk}, {verifiedData.location_district}
                  </div>
                </div>
                <div>
                  <div className="text-gray uppercase text-xs font-bold mb-4">Area</div>
                  <div className="font-bold">
                    {tab === 'flat'
                      ? `${verifiedData.area_sqft} sqft (Project)`
                      : `${verifiedData.area_acres} acres (${verifiedData.land_type})`}
                  </div>
                </div>
                <div>
                  <div className="text-gray uppercase text-xs font-bold mb-4">Registered Owner</div>
                  <div className="font-bold text-success flex items-center gap-4">
                    {verifiedData.owner_name || verifiedData.builder_name} <CheckCircle size={12} />
                  </div>
                </div>
                <div>
                  <div className="text-gray uppercase text-xs font-bold mb-4">Asking Price</div>
                  <div className="font-bold font-display text-lg">
                    {formatPrice(tab === 'flat' ? flatForm.price : landForm.price)}
                  </div>
                </div>
                <div>
                  <div className="text-gray uppercase text-xs font-bold mb-4">Encumbrance Status</div>
                  <div className="font-bold" style={{ textTransform: 'capitalize' }}>
                    {verifiedData.encumbrance_status || 'clear'}
                  </div>
                </div>
                {uploadedDoc && (
                  <div>
                    <div className="text-gray uppercase text-xs font-bold mb-4">Attached Document</div>
                    <a href={uploadedDoc.ipfs_url} target="_blank" rel="noreferrer" className="text-blue font-bold text-xs">
                      IPFS: {uploadedDoc.ipfs_hash.slice(0, 12)}… <ExternalLink size={11} style={{ display: 'inline' }} />
                    </a>
                  </div>
                )}
              </div>

              {tab === 'flat' && Array.isArray(verifiedData.available_flats) && verifiedData.available_flats.length > 0 && (
                <div className="mb-16">
                  <div className="text-gray uppercase text-xs font-bold mb-8">
                    Select Flats to Mint ({selectedFlats.length} selected)
                  </div>
                  <div className="flex flex-wrap gap-8" style={{ flexWrap: 'wrap' }}>
                    {verifiedData.available_flats.map((fno) => {
                      const active = selectedFlats.includes(fno)
                      return (
                        <button
                          key={fno}
                          type="button"
                          className={`btn btn-sm ${active ? 'btn-primary' : 'btn-outline'}`}
                          onClick={() => toggleFlat(fno)}
                        >
                          Flat {fno}
                        </button>
                      )
                    })}
                  </div>
                </div>
              )}

              <div className="bg-primary-muted border border-primary-dark p-16 rounded-md">
                <div className="font-bold text-sm text-primary-deep flex items-center gap-8 mb-8">
                  <Zap size={14} /> Algorand Tokenization Preview
                </div>
                <div className="flex justify-between text-xs mb-4">
                  <span className="text-gray">Network</span>
                  <span className="font-bold">Algorand TestNet</span>
                </div>
                <div className="flex justify-between text-xs mb-4">
                  <span className="text-gray">Asset Standard</span>
                  <span className="font-bold">ARC-3 ASA (Indivisible, total=1)</span>
                </div>
                <div className="flex justify-between text-xs">
                  <span className="text-gray">Smart Contract</span>
                  <span className="font-bold">Tock-IT PyTeal Atomic Escrow</span>
                </div>
              </div>
            </div>

            <div className="flex gap-16">
              <button className="btn btn-outline flex-1 justify-center" onClick={() => setStep(1)} disabled={submitting}>
                Back
              </button>
              <button className="btn btn-primary flex-2 justify-center" onClick={handleConfirm} disabled={submitting}>
                {submitting ? <div className="spinner border-dark" /> : 'Confirm & Tokenize Asset'}
              </button>
            </div>
            {progressMsg && (
              <div className="w-full text-center mt-16 text-sm text-primary-deep font-bold">
                ⏳ {progressMsg}
              </div>
            )}
          </div>
        )}

        {step === 3 && (
          <div className="card shadow-xl p-40 text-center anim-fade">
            <div className="inline-flex items-center justify-center w-20 h-20 rounded-full bg-success text-white mb-24 shadow-md">
              <CheckCircle size={40} />
            </div>
            <h2 className="mb-12">Property Listed on Tock-IT!</h2>
            <p className="text-gray mb-16 max-w-md mx-auto">
              Your property token(s) are minted in your wallet and listed on the decentralized marketplace.
            </p>
            {tokenResult && (
              <div className="bg-surface-2 p-16 rounded-lg text-left text-sm mb-32 mx-auto max-w-md border border-border">
                {tokenResult.ipfs_hash && (
                  <div className="flex justify-between mb-8">
                    <span className="text-gray">IPFS Metadata</span>
                    <a href={tokenResult.ipfs_url} target="_blank" rel="noreferrer" className="text-blue">
                      {tokenResult.ipfs_hash.slice(0, 12)}…
                    </a>
                  </div>
                )}
                <div className="flex justify-between mb-8">
                  <span className="text-gray">Units Listed</span>
                  <span className="font-bold">{tokenResult.no_of_flats}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-gray">Asset ID(s)</span>
                  <span className="font-bold">
                    {tokenResult.assets.map((a) => (
                      <a
                        key={a.asset_id}
                        href={explorer.asset(a.asset_id)}
                        target="_blank"
                        rel="noreferrer"
                        className="text-blue"
                        style={{ marginLeft: 6 }}
                      >
                        #{a.asset_id}
                      </a>
                    ))}
                  </span>
                </div>
              </div>
            )}
            <div className="flex justify-center gap-16">
              <button className="btn btn-outline" onClick={() => navigate('/marketplace')}>View in Marketplace</button>
              <button className="btn btn-primary" onClick={() => navigate('/activity?tab=listings')}>Manage My Listings</button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
