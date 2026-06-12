import { createContext, useContext, useState, useCallback, useEffect, useRef } from 'react'
import { PeraWalletConnect } from '@perawallet/connect'

const WalletContext = createContext(null)

const peraWallet = new PeraWalletConnect({
  chainId: 416002, // Algorand TestNet (use 416001 for MainNet)
})

export function WalletProvider({ children }) {
  const [address, setAddress] = useState(null)
  const [connecting, setConnecting] = useState(false)
  const [kycStatus, setKycStatus] = useState('none')
  const [userDetails, setUserDetails] = useState(null)
  const [sessionChecked, setSessionChecked] = useState(false)
  const [fetchingKyc, setFetchingKyc] = useState(false)
  const isConnectedRef = useRef(false)

  const shortAddress = address
    ? `${address.slice(0, 6)}…${address.slice(-4)}`
    : null

  // Check user verification status from backend
  const fetchUserStatus = useCallback(async (walletAddr) => {
    setFetchingKyc(true)
    try {
      const res = await fetch(`http://127.0.0.1:1000/api/user/status/${walletAddr}`)
      const data = await res.json()
      if (data.success) {
        if (data.verified) {
          setKycStatus('verified')
          setUserDetails(data.user)
        } else {
          setKycStatus('none')
          setUserDetails(null)
        }
      }
    } catch (err) {
      console.error("Error fetching user KYC status:", err)
    } finally {
      setFetchingKyc(false)
    }
  }, [])

  const handleDisconnectEvent = useCallback(() => {
    setAddress(null)
    setKycStatus('none')
    setUserDetails(null)
    isConnectedRef.current = false
  }, [])

  // Reconnect on page load if the user was previously connected
  useEffect(() => {
    let active = true;

    async function initSession() {
      try {
        const accounts = await peraWallet.reconnectSession()
        if (!active) return

        peraWallet.connector?.on('disconnect', handleDisconnectEvent)

        if (accounts.length) {
          const addr = accounts[0]
          setAddress(addr)
          isConnectedRef.current = true
          // Fetch user KYC status before session initialization finishes
          await fetchUserStatus(addr)
        }
      } catch (err) {
        // No previous session — do nothing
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

  // Build a wallet-like object for backwards compatibility with the rest of the app
  const wallet = address
    ? {
        address,
        short: shortAddress,
        algo_balance: 0,
        kyc_status: kycStatus,
        name: userDetails?.full_name || shortAddress,
        email: userDetails?.email || null,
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
        // Fetch user KYC status immediately
        await fetchUserStatus(addr)
      }
    } catch (error) {
      // User closed the modal or rejected — do nothing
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
    isConnectedRef.current = false
  }, [])

  const updateKyc = useCallback((status) => {
    setKycStatus(status)
    if (address) {
      fetchUserStatus(address)
    }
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
        isConnected,
        kycVerified,
        loading,
        peraWallet, // expose for signing transactions later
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
