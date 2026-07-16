# Tock-IT – Decentralized Real Estate Marketplace

Tock-IT is a blockchain-powered real estate platform built on the Algorand blockchain that aims to bring **transparency, security, and trust** to property transactions.

The project was developed after identifying a major issue in the current real estate ecosystem: **double selling of properties, fraudulent ownership claims, and lack of transparent ownership records**. For many citizens, purchasing property is one of the largest investments of their lives, yet verifying ownership and transaction history often remains difficult.

Tock-IT addresses these challenges by leveraging blockchain technology to create an immutable and transparent property marketplace.

---

## Problem Statement

Traditional real estate systems face several challenges:

* Double selling of the same property
* Fake ownership claims and document tampering
* Difficulty in verifying current ownership
* Lack of transparent ownership history
* Dependence on intermediaries and lengthy verification processes

Tock-IT aims to solve these issues by maintaining tamper-proof ownership records on the blockchain.

---

## Key Features

### Secure Wallet Integration

* Seamless integration with Pera Wallet.
* Wallet-based authentication for all blockchain interactions.

### Mandatory KYC Verification

* PAN and Email OTP verification.
* Ensures only verified users can participate in transactions.

### Property Tokenization

* Real estate assets are tokenized using Algorand Standard Assets (ASA).
* Each token represents a verified property linked to off-chain metadata.

### Ownership Verification

* Instantly verify the current owner of a property.
* Access complete ownership transfer history.

### Secure Property Marketplace

* Buy and sell properties through a decentralized platform.
* Transparent and verifiable transactions.

### Atomic Escrow Transactions

* Trustless property transfers using Algorand atomic transactions.
* Eliminates risks associated with manual intermediary processes.

### Off-Chain Metadata Storage

* Stores user profiles, KYC status, and property information using Supabase.

---

# System Architecture

```text
┌─────────────────┐
│ React Frontend  │
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ Flask Backend   │
└───────┬─────────┘
        │
 ┌──────┴──────┐
 ▼             ▼
Supabase   Algorand Blockchain
(Database)      (ASA + Escrow)
```

---

# Tech Stack

| Layer              | Technologies                 |
| ------------------ | ---------------------------- |
| Frontend           | React 19, Vite, React Router |
| Backend            | Python, Flask                |
| Database           | Supabase (PostgreSQL)        |
| Blockchain         | Algorand TestNet             |
| Smart Contracts    | PyTeal, Logic Signatures     |
| Wallet Integration | Pera Wallet                  |

---

# Workflow

### 1. Wallet Connection

Users connect their Algorand wallet through Pera Wallet.

### 2. KYC Verification

Users complete PAN and email verification before accessing marketplace features.

### 3. Property Listing

Verified sellers tokenize their properties as Algorand Standard Assets.

### 4. Marketplace Interaction

Buyers can browse listed properties, verify ownership records, and view transfer history.

### 5. Secure Purchase

Property transactions are executed using atomic escrow mechanisms.

### 6. Ownership Transfer

Ownership records are permanently updated on the blockchain.

---

# Project Structure

```text
Tock-IT/
│
├── frontend/          # React application
├── backend/           # Flask APIs and blockchain services
├── schema.sql         # Supabase database schema
├── README.md
└── .env
```

---

# Setup Instructions

## Backend

```bash
cd backend
pip install -r requirements.txt
python main.py
```

Create a `.env` file:

```env
SUPABASE_URL=
SUPABASE_KEY=

ALGOD_SERVER=
ALGOD_TOKEN=

CREATOR_ADDRESS=
CREATOR_PRIVATE_KEY=

SMTP_EMAIL=
SMTP_PASSWORD=
```

Backend server:

```text
http://localhost:1000
```

---

## Frontend

```bash
cd frontend
npm install
npm run dev
```

Frontend server:

```text
http://localhost:5173
```

---

# Future Enhancements

* Integration with Government Land Registry Systems
* AI-based fraud detection mechanisms
* Digital property document verification
* Multi-signature ownership support
* Mainnet deployment
* Integration with banking and mortgage services

---

# Impact

Tock-IT demonstrates how blockchain technology can be leveraged to solve real-world societal problems by creating a secure and transparent real estate ecosystem.

The platform enables users to:

* Verify property ownership instantly
* Track complete ownership history
* Prevent double selling and fraudulent transactions
* Conduct secure and trustless property transfers

---

# Achievement

🏆 **Winner – 1st Place, Project Based Learning (PBL) Competition**

Tock-IT was recognized for addressing a real-world problem in the real estate sector through innovative use of blockchain technology and secure decentralized architecture.

---

# Contributors

Developed as part of the **Tock-IT Project Based Learning initiative**.

Special thanks to all teammates and mentors whose support and contributions made this project possible.
