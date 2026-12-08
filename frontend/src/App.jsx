import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { Wallet, ShieldCheck } from 'lucide-react'
import { WalletProvider } from './context/WalletContext'
import { useWallet } from './context/useWallet'
import Navbar from './components/Navbar'
import Footer from './components/Footer'

import Home from './pages/Home'
import Properties from './pages/Properties'
import PropertyDetail from './pages/PropertyDetail'
import SellProperty from './pages/SellProperty'
import OwnershipCheck from './pages/OwnershipCheck'
import Activity from './pages/Activity'
import KYC from './pages/KYC'
import Escrow from './pages/Escrow'
import Legal from './pages/Legal'
import './App.css'

function ProtectedRoute({ children }) {
  const { isConnected, kycVerified, loading, connect, connecting } = useWallet()

  if (loading) {
    return (
      <div className="flex items-center justify-center p-40" style={{ minHeight: '50vh' }}>
        <div className="spinner spinner-lg" />
      </div>
    )
  }

  if (!isConnected) {
    return (
      <div className="container container-sm section text-center anim-fade">
        <div className="card">
          <div className="card-body" style={{ padding: 40 }}>
            <div className="section-chip"><ShieldCheck size={13} /> Wallet Required</div>
            <h2 style={{ marginBottom: 10 }}>Connect Your Pera Wallet</h2>
            <p className="mb-24" style={{ maxWidth: 440, margin: '0 auto 24px' }}>
              Connect your Algorand TestNet wallet via Pera Wallet to access verified marketplace actions, listing, and atomic escrow.
            </p>
            <button className="btn btn-blue btn-lg" onClick={connect} disabled={connecting}>
              <Wallet size={16} /> {connecting ? 'Connecting…' : 'Connect Pera Wallet'}
            </button>
          </div>
        </div>
      </div>
    )
  }

  if (!kycVerified) {
    return <Navigate to="/kyc" replace />
  }

  return children
}

function AppLayout() {
  return (
    <div className="app-root">
      <Navbar />
      <main className="app-main">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/marketplace" element={<ProtectedRoute><Properties /></ProtectedRoute>} />
          <Route path="/properties/:id" element={<ProtectedRoute><PropertyDetail /></ProtectedRoute>} />
          <Route path="/sell" element={<ProtectedRoute><SellProperty /></ProtectedRoute>} />
          <Route path="/ownership-check" element={<OwnershipCheck />} />
          <Route path="/activity" element={<ProtectedRoute><Activity /></ProtectedRoute>} />
          <Route path="/kyc" element={<KYC />} />
          <Route path="/escrow/:id" element={<ProtectedRoute><Escrow /></ProtectedRoute>} />
          <Route path="/legal/:topic" element={<Legal />} />

          {/* Legacy redirects */}
          <Route path="/login" element={<Navigate to="/" replace />} />
          <Route path="/dashboard" element={<Navigate to="/activity" replace />} />
          <Route path="/list-property" element={<Navigate to="/sell" replace />} />

          {/* Fallback */}
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <Footer />
    </div>
  )
}

function NotFound() {
  return (
    <div className="not-found">
      <div className="nf-code">404</div>
      <h2>Page Not Found</h2>
      <p>The page you&apos;re looking for doesn&apos;t exist.</p>
      <a href="/" className="btn btn-primary mt-12">Back to Home</a>
    </div>
  )
}

export default function App() {
  return (
    <WalletProvider>
      <BrowserRouter>
        <AppLayout />
      </BrowserRouter>
    </WalletProvider>
  )
}
