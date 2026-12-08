import { Link } from 'react-router-dom'
import { Zap, ShieldCheck, Code, Globe, ExternalLink } from 'lucide-react'
import './Footer.css'

export default function Footer() {
  return (
    <footer className="footer">
      <div className="container">
        <div className="footer-grid">
          <div className="footer-brand">
            <Link to="/" className="footer-logo">
              <img src="/logo.svg" alt="Tock-IT" width={28} height={28} style={{ borderRadius: 7 }} />
              <span>Tock-IT</span>
            </Link>
            <p>India&apos;s decentralized real estate marketplace. Own, verify, and trade properties on the Algorand blockchain.</p>
            <div className="footer-chips">
              <span className="footer-chip"><Zap size={11} /> Algorand TestNet</span>
              <span className="footer-chip"><ShieldCheck size={11} /> RERA &amp; RTC Compliant</span>
            </div>
          </div>

          <div className="footer-col">
            <h5>Platform</h5>
            <ul>
              <li><Link to="/marketplace">Marketplace</Link></li>
              <li><Link to="/sell">Sell Property</Link></li>
              <li><Link to="/ownership-check">Check Ownership</Link></li>
              <li><Link to="/activity">My Activity</Link></li>
            </ul>
          </div>

          <div className="footer-col">
            <h5>Property Types</h5>
            <ul>
              <li><Link to="/marketplace?type=flat">Flats &amp; Apartments</Link></li>
              <li><Link to="/marketplace?type=land">Land Parcels</Link></li>
              <li><Link to="/marketplace?status=listed">Active Listings</Link></li>
              <li><Link to="/marketplace?status=escrow">In Escrow</Link></li>
            </ul>
          </div>

          <div className="footer-col">
            <h5>Legal &amp; Guide</h5>
            <ul>
              <li><Link to="/legal/terms">Terms of Service</Link></li>
              <li><Link to="/legal/privacy">Privacy Policy</Link></li>
              <li><Link to="/legal/rera">RERA &amp; RTC Guidelines</Link></li>
              <li><Link to="/legal/help">Help Center</Link></li>
            </ul>
          </div>
        </div>

        <div className="footer-bottom">
          <p>© 2026 Tock-IT Technologies. Built on Algorand.</p>
          <div className="footer-social">
            <a href="https://testnet.explorer.perawallet.app/" target="_blank" rel="noreferrer" aria-label="Algorand TestNet Explorer" title="Algorand TestNet Explorer"><ExternalLink size={15} /></a>
            <a href="https://developer.algorand.org/" target="_blank" rel="noreferrer" aria-label="Algorand Developer Docs" title="Algorand Developer Docs"><Globe size={15} /></a>
            <a href="https://github.com/" target="_blank" rel="noreferrer" aria-label="Source Repository" title="Source Repository"><Code size={15} /></a>
          </div>
        </div>
      </div>
    </footer>
  )
}
