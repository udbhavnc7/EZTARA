import { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react'
import { PeraWalletConnect } from '@perawallet/connect'
import { apiFetch } from '../utils/api'

const WalletContext = createContext(null)

const peraWallet = new PeraWalletConnect({
  chainId: 416002, // Algorand TestNet (use 416001 for MainNet)
})

async function fetchTestnetBalance(addr) {
  try {
    const res = await fetch(`https://testnet-api.algonode.cloud/v2/accounts/${addr}`)
    if (!res.ok) return 0
    const data = await res.json()
    return Math.round((Number(data.amount || 0) / 1_000_000) * 10000) / 10000
  } catch {
    return 0
  }
}

export function WalletProvider({ children }) {
  const [address, setAddress] = useState(null)
  const [connecting, setConnecting] = useState(false)
  const [kycStatus, setKycStatus] = useState('none')
  const [userDetails, setUserDetails] = useState(null)
  const [algoBalance, setAlgoBalance] = useState(0)
  const [sessionChecked, setSessionChecked] = useState(false)
  const [fetchingKyc, setFetchingKyc] = useState(false)
  const isConnectedRef = useRef(false)

  const shortAddress = address
    ? `${address.slice(0, 6)}…${address.slice(-4)}`
    : null

  const fetchUserStatus = useCallback(async (walletAddr) => {
    setFetchingKyc(true)
    try {
      const [{ ok, data }, chainBal] = await Promise.all([
        apiFetch(`/api/user/status/${walletAddr}`).catch(() => ({ ok: false, data: {} })),
        fetchTestnetBalance(walletAddr),
      ])

      if (ok && data.success) {
        setUserDetails(data.user || null)
        setKycStatus(data.verified ? 'verified' : 'none')
        const backendBal = Number(data.algo_balance ?? data.user?.algo_balance ?? 0)
        setAlgoBalance(chainBal > 0 ? chainBal : backendBal)
      } else {
        setAlgoBalance(chainBal)
      }
    } catch (err) {
      console.error('Error fetching user KYC status:', err)
    } finally {
      setFetchingKyc(false)
    }
  }, [])

  const handleDisconnectEvent = useCallback(() => {
    setAddress(null)
    setKycStatus('none')
    setUserDetails(null)
    setAlgoBalance(0)
    isConnectedRef.current = false
  }, [])

  useEffect(() => {
    let active = true

    async function initSession() {
      try {
        const accounts = await peraWallet.reconnectSession()
        if (!active) return

        peraWallet.connector?.on('disconnect', handleDisconnectEvent)

        if (accounts.length) {
          const addr = accounts[0]
          setAddress(addr)
          isConnectedRef.current = true
          await fetchUserStatus(addr)
        }
      } catch {
        // No previous session
      } finally {
        if (active) {
          setSessionChecked(true)
        }
      }
    }

    initSession()
    return () => {
      active = false
    }
  }, [handleDisconnectEvent, fetchUserStatus])

  const wallet = address
    ? {
        address,
        short: shortAddress,
        algo_balance: algoBalance,
        kyc_status: kycStatus,
        name: userDetails?.full_name && userDetails.full_name !== 'Anonymous User'
          ? userDetails.full_name
          : shortAddress,
        email: userDetails?.email || null,
        pan_number: userDetails?.pan_number || null,
        phone_number: userDetails?.phone_number || null,
      }
    : null

  const isConnected = !!address

  const connect = useCallback(async () => {
    setConnecting(true)
    try {
      const accounts = await peraWallet.connect()
      peraWallet.connector?.on('disconnect', handleDisconnectEvent)

      if (accounts.length) {
        const addr = accounts[0]
        setAddress(addr)
        isConnectedRef.current = true
        await fetchUserStatus(addr)
      }
    } catch (error) {
      if (error?.data?.type !== 'CONNECT_MODAL_CLOSED') {
        console.error('Pera Wallet connect error:', error)
      }
    } finally {
      setConnecting(false)
    }
  }, [handleDisconnectEvent, fetchUserStatus])

  const disconnect = useCallback(async () => {
    try {
      await peraWallet.disconnect()
    } catch {
      // ignore
    }
    setAddress(null)
    setKycStatus('none')
    setUserDetails(null)
    setAlgoBalance(0)
    isConnectedRef.current = false
  }, [])

  const updateKyc = useCallback((status) => {
    setKycStatus(status)
    if (address) {
      fetchUserStatus(address)
    }
  }, [address, fetchUserStatus])

  const refreshWallet = useCallback(() => {
    if (address) {
      return fetchUserStatus(address)
    }
    return Promise.resolve()
  }, [address, fetchUserStatus])

  const kycVerified = kycStatus === 'verified'
  const loading = !sessionChecked || fetchingKyc

  return (
    <WalletContext.Provider
      value={{
        wallet,
        connecting,
        connect,
        disconnect,
        updateKyc,
        refreshWallet,
        isConnected,
        kycVerified,
        loading,
        peraWallet,
      }}
    >
      {children}
    </WalletContext.Provider>
  )
}

export const useWallet = () => {
  const ctx = useContext(WalletContext)
  if (!ctx) throw new Error('useWallet must be inside WalletProvider')
  return ctx
}
