-- Supabase Database Schema for Tock-it Real Estate Tokenisation Platform

-- Drop existing tables to reset schema
DROP TABLE IF EXISTS property_ownership_history CASCADE;
DROP TABLE IF EXISTS escrows CASCADE;
DROP TABLE IF EXISTS buy_requests CASCADE;
DROP TABLE IF EXISTS property_listings CASCADE;
DROP TABLE IF EXISTS apartment_records CASCADE;
DROP TABLE IF EXISTS rtc_records CASCADE;
DROP TABLE IF EXISTS rera_records CASCADE;
DROP TABLE IF EXISTS otp CASCADE;
DROP TABLE IF EXISTS users CASCADE;
DROP TABLE IF EXISTS pan CASCADE;

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 1. PAN Records Table
CREATE TABLE pan (
    pan_number CHAR(10) PRIMARY KEY CHECK (pan_number ~ '^[A-Z]{5}[0-9]{4}[A-Z]{1}$'),
    full_name VARCHAR(255) NOT NULL,
    dob DATE NOT NULL,
    email VARCHAR(255) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 2. Users Table
CREATE TABLE users (
    wallet_address VARCHAR(58) PRIMARY KEY,
    full_name VARCHAR(255) NOT NULL,
    pan_number CHAR(10) UNIQUE REFERENCES pan(pan_number) ON DELETE SET NULL,
    phone_number VARCHAR(20),
    email VARCHAR(255),
    verified BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 3. OTP Verifications Table
CREATE TABLE otp (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    phone_or_email VARCHAR(255) NOT NULL,
    otp_code CHAR(6) NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    is_used BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 4. RERA Records Table
CREATE TABLE rera_records (
    reraid VARCHAR(100) PRIMARY KEY,
    builder_name VARCHAR(255) NOT NULL,
    builder_pan CHAR(10) NOT NULL REFERENCES pan(pan_number),
    location_district VARCHAR(100) NOT NULL,
    location_taluk VARCHAR(100) NOT NULL,
    location_village VARCHAR(100) NOT NULL,
    area_sqft NUMERIC(12, 2) NOT NULL CHECK (area_sqft > 0),
    raw_doc_url TEXT,
    is_token_generated BOOLEAN NOT NULL DEFAULT FALSE,
    flat_numbers INTEGER[] NOT NULL DEFAULT '{}',
    no_of_flats INTEGER GENERATED ALWAYS AS (cardinality(flat_numbers)) STORED,
    encumbrance_status VARCHAR(30) NOT NULL DEFAULT 'clear' CHECK (encumbrance_status IN ('clear', 'mortgaged', 'disputed')),
    flat_name VARCHAR(255)
);

-- 5. RTC Records Table (Land Records)
CREATE TABLE rtc_records (
    rtc_number VARCHAR(100) PRIMARY KEY,
    owner_name VARCHAR(255) NOT NULL,
    owner_pan CHAR(10) NOT NULL REFERENCES pan(pan_number),
    owner_wallet VARCHAR(58) REFERENCES users(wallet_address) ON DELETE SET NULL,
    location_district VARCHAR(100) NOT NULL,
    location_taluk VARCHAR(100) NOT NULL,
    location_hobli VARCHAR(100) NOT NULL,
    location_village VARCHAR(100) NOT NULL,
    survey_number VARCHAR(100),
    land_type VARCHAR(50) NOT NULL CHECK (land_type IN ('Agricultural', 'Non-Agricultural', 'Residential', 'Commercial', 'Industrial')),
    area_acres NUMERIC(8,4) NOT NULL CHECK (area_acres > 0.0),
    encumbrance_status VARCHAR(30) NOT NULL DEFAULT 'clear' CHECK (encumbrance_status IN ('clear', 'mortgaged', 'disputed')),
    raw_doc_url TEXT,
    ipfs_hash VARCHAR(100),
    token_id BIGINT,
    is_token_minted BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 6. Apartment Records Table (Flats)
CREATE TABLE apartment_records (
    flat_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    reraid VARCHAR(100) REFERENCES rera_records(reraid) ON DELETE SET NULL,
    flatname VARCHAR(255) NOT NULL,
    flatno VARCHAR(50) NOT NULL,
    flat_owner_name VARCHAR(255) NOT NULL,
    flat_owner_pan CHAR(10) NOT NULL REFERENCES pan(pan_number),
    flat_owner_wallet VARCHAR(58) REFERENCES users(wallet_address) ON DELETE SET NULL,
    location_district VARCHAR(100) NOT NULL,
    location_taluk VARCHAR(100) NOT NULL,
    location_village VARCHAR(100) NOT NULL,
    area_sqft NUMERIC(10, 2) NOT NULL CHECK (area_sqft > 0.0),
    encumbrance_status VARCHAR(30) NOT NULL DEFAULT 'clear' CHECK (encumbrance_status IN ('clear', 'mortgaged', 'disputed')),
    raw_doc_url TEXT,
    ipfs_hash VARCHAR(100),
    token_id BIGINT,
    is_token_minted BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 7. Property Listings Table
CREATE TABLE property_listings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    property_type VARCHAR(20) NOT NULL CHECK (property_type IN ('flat', 'land')),
    flat_id UUID REFERENCES apartment_records(flat_id) ON DELETE SET NULL,
    rtc_number VARCHAR(100) REFERENCES rtc_records(rtc_number) ON DELETE SET NULL,
    rera_id VARCHAR(100) REFERENCES rera_records(reraid) ON DELETE SET NULL,
    token_id BIGINT NOT NULL,
    seller_wallet VARCHAR(58) NOT NULL REFERENCES users(wallet_address),
    price NUMERIC(15, 2) NOT NULL CHECK (price >= 0),
    status VARCHAR(30) NOT NULL DEFAULT 'listed' CHECK (status IN ('listed', 'unlisted', 'escrow', 'sold', 'cancelled')),
    expiry_days INTEGER DEFAULT 7 CHECK (expiry_days > 0),
    property_name VARCHAR(255) NOT NULL,
    ipfs_hash VARCHAR(100),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 8. Buy Requests Table
CREATE TABLE buy_requests(
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_id UUID NOT NULL REFERENCES property_listings(id) ON DELETE CASCADE,
    property_title VARCHAR(255) NOT NULL,
    buyer_wallet VARCHAR(58) NOT NULL REFERENCES users(wallet_address),
    buyer_name VARCHAR(255) NOT NULL,
    amount NUMERIC(15, 2) NOT NULL CHECK (amount > 0),
    status VARCHAR(30) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected', 'settled', 'cancelled')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 9. Escrows Table
CREATE TABLE escrows (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    buy_request_id UUID NOT NULL REFERENCES buy_requests(id) ON DELETE CASCADE,
    property_id UUID REFERENCES property_listings(id) ON DELETE SET NULL,
    property_title VARCHAR(255) NOT NULL,
    token_id BIGINT NOT NULL,
    escrow_address VARCHAR(58) NOT NULL,
    seller_wallet VARCHAR(58) NOT NULL REFERENCES users(wallet_address),
    buyer_wallet VARCHAR(58) NOT NULL REFERENCES users(wallet_address),
    amount NUMERIC(15, 2) NOT NULL CHECK (amount > 0),
    expiry_days INTEGER DEFAULT 7,
    token_locked BOOLEAN NOT NULL DEFAULT FALSE,
    payment_locked BOOLEAN NOT NULL DEFAULT FALSE,
    status VARCHAR(30) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'token_locked', 'payment_locked', 'settled', 'completely_settled', 'cancelled')),
    utr_number VARCHAR(100),
    utr_uploaded_at TIMESTAMP WITH TIME ZONE,
    lock_token_txid VARCHAR(100),
    lock_payment_txid VARCHAR(100),
    settle_txid VARCHAR(100),
    offchain_txid VARCHAR(100),
    expires_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 10. Property Ownership History Table (Audit Log)
    CREATE TABLE property_ownership_history (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        property_type VARCHAR(20) NOT NULL CHECK (property_type IN ('flat', 'land')),
        flat_id UUID REFERENCES apartment_records(flat_id) ON DELETE CASCADE,
        rtc_number VARCHAR(100) REFERENCES rtc_records(rtc_number) ON DELETE CASCADE,
        property_name VARCHAR(255) NOT NULL,
        previous_owner_name VARCHAR(255),
        previous_owner_pan CHAR(10),
        previous_owner_wallet VARCHAR(58),
        new_owner_name VARCHAR(255) NOT NULL,
        new_owner_pan CHAR(10) NOT NULL,
        new_owner_wallet VARCHAR(58) NOT NULL,
        transaction_signature VARCHAR(100),
        transfer_date TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
    );

-- 11. Performance Indexes
CREATE INDEX idx_pan_num ON pan (pan_number);
CREATE INDEX idx_users_wallet ON users (wallet_address);
CREATE INDEX idx_rera_location ON rera_records (location_district, location_taluk, location_village);
CREATE INDEX idx_rera_builder ON rera_records (builder_pan);
CREATE INDEX idx_rtc_location ON rtc_records (location_district, location_taluk, location_village);
CREATE INDEX idx_rtc_owner ON rtc_records (owner_pan);
CREATE INDEX idx_rtc_wallet ON rtc_records (owner_wallet);
CREATE INDEX idx_apt_rera ON apartment_records (reraid);
CREATE INDEX idx_apt_owner ON apartment_records (flat_owner_pan);
CREATE INDEX idx_apt_wallet ON apartment_records (flat_owner_wallet);
CREATE INDEX idx_apt_location ON apartment_records (location_district, location_taluk, location_village);
CREATE INDEX idx_listings_flat ON property_listings (flat_id);
CREATE INDEX idx_listings_rtc ON property_listings (rtc_number);
CREATE INDEX idx_listings_status ON property_listings (status);
CREATE INDEX idx_buy_req_listing ON buy_requests (listing_id);
CREATE INDEX idx_escrows_buy_req ON escrows (buy_request_id);
CREATE INDEX idx_history_flat ON property_ownership_history (flat_id);
CREATE INDEX idx_history_rtc ON property_ownership_history (rtc_number);

-- 12. Automated Triggers for Ownership Transfers
-- Trigger for Apartment Records Ownership History
CREATE OR REPLACE FUNCTION log_apartment_ownership_change()
RETURNS TRIGGER AS $$
BEGIN
    IF (OLD.flat_owner_wallet IS DISTINCT FROM NEW.flat_owner_wallet) OR 
       (OLD.flat_owner_name IS DISTINCT FROM NEW.flat_owner_name) OR
       (OLD.flat_owner_pan IS DISTINCT FROM NEW.flat_owner_pan) THEN
        INSERT INTO property_ownership_history (
            property_type,
            flat_id,
            property_name,
            previous_owner_name,
            previous_owner_pan,
            previous_owner_wallet,
            new_owner_name,
            new_owner_pan,
            new_owner_wallet
        ) VALUES (
            'flat',
            NEW.flat_id,
            NEW.flatname || ' - Flat ' || NEW.flatno,
            OLD.flat_owner_name,
            OLD.flat_owner_pan,
            OLD.flat_owner_wallet,
            NEW.flat_owner_name,
            NEW.flat_owner_pan,
            NEW.flat_owner_wallet
        );
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trigger_apartment_ownership_history
AFTER UPDATE ON apartment_records
FOR EACH ROW
EXECUTE FUNCTION log_apartment_ownership_change();

-- Trigger for RTC Records (Land) Ownership History
CREATE OR REPLACE FUNCTION log_rtc_ownership_change()
RETURNS TRIGGER AS $$
BEGIN
    IF (OLD.owner_wallet IS DISTINCT FROM NEW.owner_wallet) OR 
       (OLD.owner_name IS DISTINCT FROM NEW.owner_name) OR
       (OLD.owner_pan IS DISTINCT FROM NEW.owner_pan) THEN
        INSERT INTO property_ownership_history (
            property_type,
            rtc_number,
            property_name,
            previous_owner_name,
            previous_owner_pan,
            previous_owner_wallet,
            new_owner_name,
            new_owner_pan,
            new_owner_wallet
        ) VALUES (
            'land',
            NEW.rtc_number,
            'Land - ' || NEW.location_village || ' (' || COALESCE(NEW.survey_number, NEW.rtc_number) || ')',
            OLD.owner_name,
            OLD.owner_pan,
            OLD.owner_wallet,
            NEW.owner_name,
            NEW.owner_pan,
            NEW.owner_wallet
        );
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trigger_rtc_ownership_history
AFTER UPDATE ON rtc_records
FOR EACH ROW
EXECUTE FUNCTION log_rtc_ownership_change();

-- 13. Seed Data
INSERT INTO pan (pan_number, full_name, dob, email) VALUES
('ABCDE1234F', 'Oswin', '1990-05-15', 'menezesoswin6@gmail.com'),
('FGHIJ7890U', 'Shravan', '1975-12-05', 'menezesoswin6@gmail.com'),
('KLMNO9012S', 'Moneet', '1992-08-10', 'menezesoswin6@gmail.com'),
('VWXYZ3456T', 'Siddharth', '1988-03-25', 'menezesoswin6@gmail.com'),
('XYZPQ5678R', 'Manvith', '1985-11-20', 'menezesoswin6@gmail.com')
ON CONFLICT (pan_number) DO NOTHING;

INSERT INTO rera_records (reraid, builder_name, builder_pan, location_district, location_taluk, location_village, area_sqft, is_token_generated, flat_numbers, encumbrance_status, flat_name) VALUES
('PRM/KA/RERA/001', 'Manvith', 'XYZPQ5678R', 'Bengaluru Urban', 'Bengaluru South', 'Begur', 15000.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'clear', 'Manvith Residency'),
('PRM/KA/RERA/002', 'Moneet', 'KLMNO9012S', 'Bengaluru Urban', 'Bengaluru North', 'Yelahanka', 18000.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'clear', 'Moneet Heights'),
('PRM/KA/RERA/003', 'Manvith', 'XYZPQ5678R', 'Bengaluru Urban', 'Bengaluru East', 'Whitefield', 22000.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'mortgaged', 'Green Valley Apartments'),
('PRM/KA/RERA/004', 'Moneet', 'KLMNO9012S', 'Bengaluru Urban', 'Bengaluru South', 'JP Nagar', 17500.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'clear', 'Skyline Residency'),
('PRM/KA/RERA/005', 'Manvith', 'XYZPQ5678R', 'Bengaluru Rural', 'Devanahalli', 'Bidalur', 25000.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'clear', 'Lakeview Towers'),
('PRM/KA/RERA/006', 'Moneet', 'KLMNO9012S', 'Bengaluru Urban', 'Bengaluru East', 'Marathahalli', 19000.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'disputed', 'Royal Orchid Enclave'),
('PRM/KA/RERA/007', 'Manvith', 'XYZPQ5678R', 'Bengaluru Urban', 'Bengaluru North', 'Hebbal', 21000.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'clear', 'Silver Oak Residency'),
('PRM/KA/RERA/008', 'Moneet', 'KLMNO9012S', 'Bengaluru Urban', 'Bengaluru South', 'Electronic City', 16500.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'clear', 'Sunrise Gardens'),
('PRM/KA/RERA/009', 'Manvith', 'XYZPQ5678R', 'Bengaluru Urban', 'Bengaluru East', 'KR Puram', 23000.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'clear', 'Emerald Heights'),
('PRM/KA/RERA/010', 'Moneet', 'KLMNO9012S', 'Bengaluru Urban', 'Bengaluru South', 'Bannerghatta', 20000.00, false, ARRAY[101, 102, 103, 104, 105, 201, 202, 203, 204, 205], 'clear', 'Palm Meadows Residency'),
('PRM/KA/RERA/011', 'Oswin', 'ABCDE1234F', 'Bengaluru Urban', 'Bengaluru South', 'Begur', 28000.00, false, ARRAY[101, 102], 'clear', 'Ocean View Residency'),
('PRM/KA/RERA/012', 'Oswin', 'ABCDE1234F', 'Bengaluru Urban', 'Bengaluru South', 'Kengeri', 12000.00, false, ARRAY[101, 102], 'clear', 'Oswin Residency')
ON CONFLICT (reraid) DO NOTHING;

INSERT INTO rtc_records (rtc_number, owner_name, owner_pan, location_district, location_taluk, location_hobli, location_village, survey_number, land_type, area_acres, encumbrance_status, is_token_minted) VALUES
('RTC/KA/BLR/001', 'Oswin', 'ABCDE1234F', 'Bengaluru Rural', 'Devanahalli', 'Kasaba', 'Bidalur', 'SRV/BLR/2024/101', 'Residential', 1.2500, 'clear', false),
('RTC/KA/BLR/002', 'Shravan', 'FGHIJ7890U', 'Bengaluru Rural', 'Doddaballapur', 'Madhure', 'Kanaswadi', 'SRV/BLR/2024/102', 'Agricultural', 3.5000, 'clear', false),
('RTC/KA/BLR/003', 'Siddharth', 'VWXYZ3456T', 'Bengaluru Urban', 'Anekal', 'Sarjapur', 'Dommasandra', 'SRV/BLR/2024/103', 'Commercial', 0.7500, 'clear', false),
('RTC/KA/BLR/004', 'Manvith', 'XYZPQ5678R', 'Mysuru', 'Mysuru', 'Kasaba', 'Hinkal', 'SRV/MYS/2024/104', 'Non-Agricultural', 2.0000, 'mortgaged', false),
('RTC/KA/BLR/005', 'Moneet', 'KLMNO9012S', 'Mandya', 'Maddur', 'Koppa', 'Koppa', 'SRV/MND/2024/105', 'Agricultural', 4.1000, 'disputed', false)
ON CONFLICT (rtc_number) DO NOTHING;
