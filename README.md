# EZTARA – Decentralized Real Estate Marketplace

EZTARA is a blockchain-powered real estate platform built on **Algorand TestNet** that brings **transparency, security, and trust** to property transactions.

The project addresses core real estate ecosystem problems: **double selling of properties, fraudulent ownership claims, and opaque ownership transfer history**.

---

## Key Features

### Secure Wallet Integration
* Pera Wallet integration on Algorand TestNet (`chainId: 416002`).
* Wallet-based authentication and live TestNet ALGO balance display.

### Mandatory KYC Verification
* PAN format & government registry verification + 6-digit Email OTP (with SMTP + console dev fallback).
* Prevents duplicate PAN linking across wallets.

### Flat & Land Property Tokenization
* **Flats / Apartments**: Verified via **RERA ID** (`rera_records`), supports selective flat minting, ARC-3 ASA creation (`total=1, decimals=0`), and IPFS pinning via Pinata.
* **Land Parcels**: Verified via **RTC Number / Survey Number** (`rtc_records`), ARC-3 ASA creation, and IPFS pinning.
* **Document Attachment**: Upload property deeds/documents directly to IPFS (`/api/upload-doc`).
* **Secondary Resale & Listing Management**: Verified owners can relist owned assets, unlist/relist active properties, and update asking prices.

### Ownership Verification & Audit History
* Public lookup by **RERA ID**, **RTC / Survey Number**, or **Algorand ASA ID** (`/ownership-check`).
* Displays masked PAN, wallet verification, encumbrance status, Algorand Explorer links, and chronological ownership transfer history.

### Atomic Escrow Transactions
* Stateless **PyTeal LogicSig** smart contract enforcing atomic settlement: ASA to buyer, ALGO to seller, and Phase 3 buyer freeze protection.
* Supports off-chain UTR submission, seller UTR approval (unfreeze), cancellation prior to lock, and post-expiry clawback on buyer default.

---

## System Architecture

```text
┌─────────────────┐
│ React Frontend  │  (Vite + React 19 + Pera Wallet)
└────────┬────────┘
         │  (/api proxy)
         ▼
┌─────────────────┐
│ Flask Backend   │  (Python REST API + PyTeal)
└───────┬─────────┘
        │
 ┌──────┴──────┬───────────────┐
 ▼             ▼               ▼
Supabase   Algorand TestNet   Pinata
(Postgres)  (ASA + LogicSig)  (IPFS)
```

---

## Setup Instructions

### 1. Database (Supabase)
Run [`schema.sql`](schema.sql) in the Supabase SQL Editor to create all tables, indexes, ownership-history triggers, and seed `pan`, `rera_records`, and `rtc_records` data.

### 2. Backend

```bash
cd backend
pip install -r requirements.txt
cp .env.example .env
# Fill SUPABASE_URL, SUPABASE_SERVICE_KEY, PINATA_API_KEY, PINATA_SECRET_API_KEY, CREATOR_MNEMONIC
python main.py
```

Backend server runs on `http://localhost:1000`.

Run backend unit tests:
```bash
python -m pytest -v backend/tests/test_api.py
```

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

Frontend dev server runs on `http://localhost:5173` (proxies `/api` and `/health` to `http://127.0.0.1:1000`).

Lint and production build:
```bash
cd frontend
npm run lint
npm run build
```

---

## Future Enhancements

* Live Government RERA / Bhoomi API integration (replacing seeded registry tables)
* AI-assisted document OCR & tampering checks before IPFS pinning
* Multi-signature / co-owner fractional ownership ASAs
* Algorand MainNet deployment & automated scheduled escrow expiry monitors
* Banking / UPI webhook verification for UTR settlement
