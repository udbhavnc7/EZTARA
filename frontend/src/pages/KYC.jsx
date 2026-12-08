import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { Shield, CheckCircle, XCircle, FileText, Zap, Key, Wallet } from 'lucide-react'
import { useWallet } from '../context/WalletContext'
import { apiFetch } from '../utils/api'
import './KYC.css'

const PAN_REGEX = /^[A-Z]{5}[0-9]{4}[A-Z]$/

export default function KYC() {
  const { wallet, updateKyc, connect, connecting } = useWallet()
  const navigate = useNavigate()

  const [pan, setPan] = useState('')
  const [otp, setOtp] = useState('')
  const [step, setStep] = useState(1)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [emailSentTo, setEmailSentTo] = useState('')
  const [cooldown, setCooldown] = useState(0)

  useEffect(() => {
    if (cooldown <= 0) return undefined
    const t = setTimeout(() => setCooldown((c) => c - 1), 1000)
    return () => clearTimeout(t)
  }, [cooldown])

  if (!wallet) {
    return (
      <div className="container container-sm section text-center anim-fade">
        <div className="card p-40">
          <h2 className="mb-12">Connect Wallet for KYC</h2>
          <p className="text-gray mb-24">Connect your Pera Wallet on Algorand TestNet to verify your identity.</p>
          <button className="btn btn-blue btn-lg" onClick={connect} disabled={connecting}>
            <Wallet size={16} /> {connecting ? 'Connecting…' : 'Connect Pera Wallet'}
          </button>
        </div>
      </div>
    )
  }

  if (wallet.kyc_status === 'verified') {
    return (
      <div className="kyc-page">
        <div className="container-sm">
          <div className="kyc-status-card animate-fade">
            <div className="kyc-status-icon verified"><CheckCircle size={32} /></div>
            <h2>KYC Verified ✓</h2>
            <p>Your identity has been verified. You can now list properties, buy, and participate in escrow transactions.</p>
            <div className="kyc-perms">
              <span className="kyc-perm"><CheckCircle size={13} /> List Properties</span>
              <span className="kyc-perm"><CheckCircle size={13} /> Request Purchase</span>
              <span className="kyc-perm"><CheckCircle size={13} /> Escrow Transactions</span>
              <span className="kyc-perm"><CheckCircle size={13} /> Token Transfers</span>
            </div>
            <div className="flex gap-12 mt-24">
              <button className="btn btn-primary" onClick={() => navigate('/sell')}>
                <Zap size={15} /> List a Property
              </button>
              <button className="btn btn-outline" onClick={() => navigate('/marketplace')}>Browse Properties</button>
            </div>
          </div>
        </div>
      </div>
    )
  }

  const handleInitiate = async () => {
    const cleanPan = pan.trim().toUpperCase()
    if (!PAN_REGEX.test(cleanPan)) {
      setError('Enter a valid 10-character PAN (e.g. ABCDE1234F)')
      return
    }
    setError('')
    setLoading(true)
    try {
      const { ok, data } = await apiFetch('/api/kyc/initiate', {
        method: 'POST',
        body: JSON.stringify({ wallet_address: wallet.address, pan_number: cleanPan }),
      })
      if (ok && data.success) {
        if (data.verified) {
          updateKyc('verified')
        } else {
          setEmailSentTo(data.email)
          setStep(2)
          setCooldown(30)
        }
      } else {
        setError(data.error || 'Failed to initiate KYC')
      }
    } catch {
      setError('Server error while initiating KYC')
    } finally {
      setLoading(false)
    }
  }

  const handleVerify = async () => {
    if (!otp.trim() || otp.trim().length !== 6) {
      setError('Please enter a valid 6-digit OTP')
      return
    }
    setError('')
    setLoading(true)
    try {
      const { ok, data } = await apiFetch('/api/kyc/verify', {
        method: 'POST',
        body: JSON.stringify({
          wallet_address: wallet.address,
          pan_number: pan.trim().toUpperCase(),
          otp_code: otp.trim(),
        }),
      })
      if (ok && data.success) {
        updateKyc('verified')
      } else {
        setError(data.error || 'Invalid or expired OTP')
      }
    } catch {
      setError('Server error while verifying OTP')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="kyc-page pb-80">
      <div className="container-sm">
        <div className="kyc-header mb-40 text-center">
          <h1>Identity Verification</h1>
          <p className="text-gray">Complete KYC verification to unlock all Tock-IT marketplace features</p>
        </div>

        <div className="kyc-panel card animate-fade mx-auto" style={{ maxWidth: 500 }}>
          <div className="card-body p-40">
            {error && (
              <div
                className="alert alert-error mb-24 flex gap-8 items-center"
              >
                <XCircle size={16} /> {error}
              </div>
            )}

            {step === 1 && (
              <div className="kyc-form-step">
                <div className="flex items-center gap-12 mb-24">
                  <div className="bg-primary-muted p-12 rounded-full text-primary-dark">
                    <FileText size={24} />
                  </div>
                  <h3 className="m-0">Enter PAN Details</h3>
                </div>
                <p className="kyc-step-desc mb-32 text-gray" style={{ lineHeight: 1.6 }}>
                  Provide your PAN card number. We will send a 6-digit OTP to the email address registered with this PAN.
                </p>

                <div className="form-group mb-32">
                  <label className="form-label font-bold mb-8">PAN Card Number <span className="text-error">*</span></label>
                  <input
                    type="text"
                    className="form-input text-lg uppercase tracking-wider"
                    placeholder="ABCDE1234F"
                    value={pan}
                    onChange={(e) => setPan(e.target.value.toUpperCase())}
                    maxLength={10}
                  />
                  <span className="form-hint mt-8 text-xs text-gray">Required for government compliance and RERA/RTC ownership matching.</span>
                </div>

                <button
                  className="btn btn-primary w-full btn-lg mt-8"
                  onClick={handleInitiate}
                  disabled={loading}
                >
                  {loading ? <div className="spinner border-dark mx-auto" /> : 'Send OTP via Email'}
                </button>
              </div>
            )}

            {step === 2 && (
              <div className="kyc-form-step">
                <div className="flex items-center gap-12 mb-24">
                  <div className="bg-success-muted p-12 rounded-full text-success">
                    <Key size={24} />
                  </div>
                  <h3 className="m-0">OTP Verification</h3>
                </div>
                <p className="kyc-step-desc mb-32 text-gray" style={{ lineHeight: 1.6 }}>
                  We&apos;ve sent a 6-digit verification code to <strong className="text-dark">{emailSentTo}</strong>.
                  The code is valid for 10 minutes.
                </p>

                <div className="form-group mb-16">
                  <label className="form-label font-bold mb-8">Enter 6-Digit OTP <span className="text-error">*</span></label>
                  <input
                    type="text"
                    className="form-input text-2xl text-center font-mono"
                    style={{ letterSpacing: '0.4em', padding: '14px' }}
                    placeholder="------"
                    value={otp}
                    onChange={(e) => setOtp(e.target.value.replace(/\D/g, ''))}
                    maxLength={6}
                  />
                </div>

                <div className="text-right mb-16">
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    disabled={loading || cooldown > 0}
                    onClick={handleInitiate}
                  >
                    {cooldown > 0 ? `Resend OTP in ${cooldown}s` : 'Resend OTP'}
                  </button>
                </div>

                <div className="flex gap-16 mt-8">
                  <button className="btn btn-outline flex-1" onClick={() => setStep(1)} disabled={loading}>
                    Back
                  </button>
                  <button
                    className="btn btn-primary flex-2"
                    onClick={handleVerify}
                    disabled={loading}
                  >
                    {loading
                      ? <div className="spinner border-dark mx-auto" />
                      : <div className="flex items-center gap-8 justify-center"><Shield size={16} /> Verify &amp; Complete KYC</div>}
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
