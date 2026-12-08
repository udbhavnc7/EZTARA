import { useParams, Link } from 'react-router-dom'
import { ShieldCheck, FileText, HelpCircle, ArrowLeft } from 'lucide-react'

const CONTENT = {
  terms: {
    title: 'Terms of Service',
    icon: FileText,
    sections: [
      {
        heading: '1. Platform Role',
        body: 'Tock-IT provides non-custodial smart contract infrastructure on Algorand TestNet paired with off-chain RERA/RTC registry verification and PAN-based KYC.'
      },
      {
        heading: '2. Atomic Escrow & Settlement',
        body: 'Accepted purchase requests lock the seller’s property ASA and the buyer’s ALGO consideration in a stateless PyTeal LogicSig contract. On-chain swap occurs automatically once both sides fulfill their lock transactions.'
      },
      {
        heading: '3. Off-Chain Registration & Clawback',
        body: 'Following atomic swap, the ASA remains temporarily frozen until off-chain fiat/registration settlement (UTR) is confirmed by the seller. If the buyer defaults past expiry, the seller may trigger clawback to reclaim the ASA.'
      }
    ]
  },
  privacy: {
    title: 'Privacy Policy',
    icon: ShieldCheck,
    sections: [
      {
        heading: '1. Identity & KYC Data',
        body: 'PAN numbers, email addresses, and OTP verification records are stored securely in Supabase solely to verify legal property ownership and comply with KYC checks.'
      },
      {
        heading: '2. Public Blockchain Data',
        body: 'Algorand wallet addresses, ASA IDs, LogicSig escrow addresses, and transaction signatures are publicly visible on the Algorand ledger. Sensitive PAN numbers are masked on public ownership check screens.'
      }
    ]
  },
  rera: {
    title: 'RERA & RTC Verification Guidelines',
    icon: ShieldCheck,
    sections: [
      {
        heading: 'Flats & Apartments (RERA)',
        body: 'Builders and owners verify apartment projects using their registered RERA ID. Each unit is minted as an indivisible ARC-3 Algorand Standard Asset (total=1, decimals=0) pinned to IPFS.'
      },
      {
        heading: 'Land Parcels (RTC / Survey)',
        body: 'Land owners verify parcels via RTC Number or Survey Number. Disputed properties are automatically blocked from tokenisation and marketplace listing.'
      }
    ]
  },
  help: {
    title: 'Help Center & Workflow',
    icon: HelpCircle,
    sections: [
      {
        heading: 'Step 1 — Connect Pera Wallet & Complete KYC',
        body: 'Connect your Algorand TestNet Pera Wallet and verify your 10-character PAN via 6-digit email OTP.'
      },
      {
        heading: 'Step 2 — Verify & Tokenize Property',
        body: 'Go to Sell Property, verify your RERA ID (flats) or RTC/Survey number (land), pin metadata to IPFS, and sign ASA opt-in transactions in Pera Wallet.'
      },
      {
        heading: 'Step 3 — Atomic Escrow & Off-Chain UTR',
        body: 'Buyers submit purchase requests; sellers accept to deploy the PyTeal LogicSig escrow. Once both token and ALGO payment are locked, atomic swap runs automatically, followed by UTR confirmation to unfreeze the title token.'
      }
    ]
  }
}

export default function Legal() {
  const { topic = 'help' } = useParams()
  const doc = CONTENT[topic] || CONTENT.help
  const Icon = doc.icon

  return (
    <div className="container container-sm section anim-fade">
      <Link to="/" className="btn btn-ghost btn-sm mb-16">
        <ArrowLeft size={14} /> Back to Home
      </Link>
      <div className="card">
        <div className="card-body" style={{ padding: 36 }}>
          <div className="section-chip"><Icon size={13} /> Tock-IT Documentation</div>
          <h1 style={{ fontSize: '2rem', marginBottom: 24 }}>{doc.title}</h1>
          <div className="flex flex-col gap-24">
            {doc.sections.map((sec) => (
              <div key={sec.heading}>
                <h3 style={{ marginBottom: 8 }}>{sec.heading}</h3>
                <p style={{ lineHeight: 1.7 }}>{sec.body}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
