"""
rera_token_create.py
─────────────────────
1.  Fetch a RERA record from Supabase by its RERA-ID.
2.  Pin that record's metadata to IPFS via Pinata.
3.  Create N Algorand Standard Assets (one per flat).
4.  Transfer every ASA into the seller's wallet.

Environment variables required (loaded from .env):
    SUPABASE_URL, SUPABASE_SERVICE_KEY,
    PINATA_API_KEY, PINATA_SECRET_API_KEY,
    ALGOD_ADDRESS, ALGOD_TOKEN,
    CREATOR_MNEMONIC          ← the backend "creator" account that
                                 funds ASA creation & opt-in txns.
"""

import json, os, hashlib
from datetime import datetime
from typing import Any

import requests
from algosdk import mnemonic, account, transaction
from algosdk.v2client import algod
from supabase import create_client, Client


# ──────────────────────────────────────────────
#  CONFIG  (all read from env / .env)
# ──────────────────────────────────────────────
SUPABASE_URL: str = os.environ["SUPABASE_URL"]
SUPABASE_KEY: str = os.environ["SUPABASE_SERVICE_KEY"]
PINATA_API_KEY: str = os.environ["PINATA_API_KEY"]
PINATA_SECRET: str = os.environ["PINATA_SECRET_API_KEY"]
ALGOD_ADDRESS: str = os.environ["ALGOD_ADDRESS"]
ALGOD_TOKEN: str = os.environ["ALGOD_TOKEN"]
CREATOR_MNEMONIC: str = os.environ["CREATOR_MNEMONIC"]

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
algod_client = algod.AlgodClient(ALGOD_TOKEN, ALGOD_ADDRESS)

# Derive creator keys
CREATOR_SK = mnemonic.to_private_key(CREATOR_MNEMONIC)
CREATOR_ADDR = account.address_from_private_key(CREATOR_SK)


# ──────────────────────────────────────────────
#  1 ▸ SUPABASE – fetch RERA row
# ──────────────────────────────────────────────
def fetch_rera_record(rera_id: str) -> dict[str, Any]:
    """Fetch the real RERA record from Supabase."""
    res = supabase.table("rera_records").select("*").eq("reraid", rera_id).execute()
    if not res.data:
        raise ValueError(f"RERA ID {rera_id} not found in database.")
    return res.data[0]


# ──────────────────────────────────────────────
#  2 ▸ PINATA – pin JSON metadata to IPFS
# ──────────────────────────────────────────────
PINATA_PIN_URL = "https://api.pinata.cloud/pinning/pinJSONToIPFS"

def pin_metadata_to_ipfs(record: dict) -> str:
    """
    Pin the RERA record as JSON to IPFS via Pinata.
    Returns the IPFS CID (hash).
    """
    # Build a clean metadata payload
    metadata_payload = {
        "standard": "arc3",
        "name": f"TOCKIT-{record['reraid']}",
        "description": (
            f"Tokenised real-estate asset registered under "
            f"RERA ID {record['reraid']}"
        ),
        "image": "ipfs://bafybeifx7yeb55armcsxwwitkymga5xf53dxiarykms3ywewcvfzzkbbwm", 
        "image_mimetype": "image/png",
        "properties": {
            "reraid": record["reraid"],
            "owner_name": record.get("builder_name", ""),
            "owner_pan": record.get("builder_pan", ""),
            "location": {
                "district": record.get("location_district", ""),
                "taluk": record.get("location_taluk", ""),
                "village": record.get("location_village", ""),
            },
            "area_sqft": str(record.get("area_sqft", "")),
            "encumbrance_status": record.get("encumbrance_status", "clear"),
            "raw_doc_url": record.get("raw_doc_url", ""),
            "no_of_flats": int(record.get("no_of_flats", 1)),
        },
        "pinned_at": datetime.utcnow().isoformat(),
    }

    headers = {
        "pinata_api_key": PINATA_API_KEY,
        "pinata_secret_api_key": PINATA_SECRET,
        "Content-Type": "application/json",
    }

    body = {
        "pinataContent": metadata_payload,
        "pinataMetadata": {"name": f"rera-{record['reraid']}"},
    }

    resp = requests.post(PINATA_PIN_URL, json=body, headers=headers, timeout=30)
    resp.raise_for_status()
    ipfs_hash = resp.json()["IpfsHash"]
    return ipfs_hash


# ──────────────────────────────────────────────
#  3 ▸ ALGORAND – create ASAs + transfer
# ──────────────────────────────────────────────
def _wait_for_confirmation(txid: str, timeout: int = 10) -> dict:
    """Block until the txn is confirmed or times out."""
    try:
        result = transaction.wait_for_confirmation(algod_client, txid, timeout)
        return result
    except Exception as exc:
        raise RuntimeError(f"Txn {txid} failed confirmation: {exc}") from exc


from algosdk import encoding

def initiate_tokenise(rera_id: str, seller_wallet: str, price: float = 0.0) -> dict:
    """
    Step 1 Pipeline:
      fetch mock -> pin IPFS -> create N ASAs -> build unsigned opt-in txns.

    Returns payload with unsigned transactions for the frontend to sign.
    """
    record = fetch_rera_record(rera_id)
    ipfs_hash = pin_metadata_to_ipfs(record)

    total_flats = max(1, int(record.get("no_of_flats", 1)))
    
    created_assets = []
    unsigned_opt_in_txns_b64 = []

    ipfs_url = f"ipfs://{ipfs_hash}#arc3"
    metadata_hash = hashlib.sha256(ipfs_url.encode()).digest()

    for i in range(1, total_flats + 1):
        params = algod_client.suggested_params()

        flat_numbers = record.get("flat_numbers", [])
        flatno = str(flat_numbers[i-1]) if (i-1) < len(flat_numbers) else str(i)

        suffix = f"-F{flatno}"
        arc3_tag = "@arc3"
        prefix = "TOCKIT-"
        max_rera_len = 32 - len(prefix) - len(suffix) - len(arc3_tag)
        short_rera = rera_id[-max_rera_len:] if len(rera_id) > max_rera_len else rera_id
        final_asset_name = f"{prefix}{short_rera}{suffix}{arc3_tag}"

        # 1. Create ASA
        create_txn = transaction.AssetConfigTxn(
            sender=CREATOR_ADDR,
            sp=params,
            total=1,
            decimals=0,
            default_frozen=False,
            unit_name="TOCKIT",
            asset_name=final_asset_name,
            url=ipfs_url,
            metadata_hash=metadata_hash,
            manager=CREATOR_ADDR,
            reserve=CREATOR_ADDR,
            freeze=CREATOR_ADDR,
            clawback=CREATOR_ADDR,
            strict_empty_address_check=False,
        )
        signed_create = create_txn.sign(CREATOR_SK)
        create_txid = algod_client.send_transaction(signed_create)
        result = _wait_for_confirmation(create_txid)
        asset_id = result["asset-index"]
        created_assets.append({"asset_id": asset_id, "flat_index": i})
        
        # 2. Build unsigned opt-in txn for seller
        params = algod_client.suggested_params()
        opt_in_txn = transaction.AssetTransferTxn(
            sender=seller_wallet,
            sp=params,
            receiver=seller_wallet,
            amt=0,
            index=asset_id
        )
        unsigned_opt_in_txns_b64.append(encoding.msgpack_encode(opt_in_txn))

    return {
        "rera_id": rera_id,
        "seller_wallet": seller_wallet,
        "price": price,
        "ipfs_hash": ipfs_hash,
        "ipfs_url": f"https://gateway.pinata.cloud/ipfs/{ipfs_hash}",
        "no_of_flats": total_flats,
        "assets": created_assets,
        "unsigned_txns": unsigned_opt_in_txns_b64
    }

def complete_tokenise(seller_wallet: str, signed_txns_b64: list, asset_ids: list, rera_id: str, price: float, expiry_days: int = 7):
    """
    Step 2 Pipeline:
      submit signed opt-in txns -> transfer from creator -> update DB.
    """
    # 0. Fetch rera_records
    print(f"[DB] Fetching rera_records for reraid: {rera_id}")
    res_rera = supabase.table("rera_records").select("*").eq("reraid", rera_id).execute()
    print(f"[DB] rera_records response: {res_rera}")
    if not res_rera.data:
        raise ValueError(f"RERA ID {rera_id} not found in database.")
    rera_record = res_rera.data[0]

    # 1. Submit the user-signed opt-in transactions
    try:
        for signed_b64 in signed_txns_b64:
            txid = algod_client.send_raw_transaction(signed_b64)
            _wait_for_confirmation(txid)
    except Exception as e:
        raise ValueError(f"Failed to opt-in from signed txns: {str(e)}")

    # 2. Transfer ASAs from Creator to Seller and record in DB
    for i, asset_id in enumerate(asset_ids):
        params = algod_client.suggested_params()
        xfer_txn = transaction.AssetTransferTxn(
            sender=CREATOR_ADDR,
            sp=params,
            receiver=seller_wallet,
            amt=1,
            index=asset_id
        )
        stxn_xfer = xfer_txn.sign(CREATOR_SK)
        txid_xfer = algod_client.send_transaction(stxn_xfer)
        _wait_for_confirmation(txid_xfer)

        # 3. Create apartment_records and property_listings
        try:
            # Determine flat number
            flat_numbers = rera_record.get("flat_numbers", [])
            flatno = str(flat_numbers[i]) if i < len(flat_numbers) else str(i+1)

            # Calculate individual flat area
            no_of_flats = rera_record.get("no_of_flats") or 1
            area_sqft = float(rera_record.get("area_sqft", 0)) / no_of_flats

            # Insert into apartment_records
            apt_data = {
                "reraid": rera_id,
                "flatname": rera_record.get("flat_name") or rera_record.get("builder_name"),
                "flatno": flatno,
                "flat_owner_name": rera_record.get("builder_name"),
                "flat_owner_pan": rera_record.get("builder_pan"),
                "flat_owner_wallet": seller_wallet,
                "location_district": rera_record.get("location_district"),
                "location_taluk": rera_record.get("location_taluk"),
                "location_village": rera_record.get("location_village"),
                "area_sqft": area_sqft,
                "encumbrance_status": rera_record.get("encumbrance_status", "clear"),
                "token_id": asset_id,
                "is_token_minted": True
            }
            print(f"[DB] Inserting into apartment_records. Payload: {apt_data}")
            res_apt = supabase.table("apartment_records").insert(apt_data).execute()
            print(f"[DB] apartment_records response: {res_apt}")
            flat_id = res_apt.data[0]["flat_id"]

            # Insert into property_listings
            listing_data = {
                "property_type": "flat",
                "flat_id": flat_id,
                "property_name": f"{rera_record.get('flat_name') or rera_record.get('builder_name')} - Flat {flatno}",
                "rera_id": rera_id,
                "token_id": asset_id,
                "seller_wallet": seller_wallet,
                "price": float(price),
                "status": "listed",
                "expiry_days": expiry_days
            }
            print(f"[DB] Inserting into property_listings. Payload: {listing_data}")
            res_listing = supabase.table("property_listings").insert(listing_data).execute()
            print(f"[DB] property_listings response: {res_listing}")

            # Insert into property_ownership_history
            history_data = {
                "property_type": "flat",
                "flat_id": flat_id,
                "property_name": f"{rera_record.get('flat_name') or rera_record.get('builder_name')} - Flat {flatno}",
                "new_owner_name": rera_record.get("builder_name"),
                "new_owner_pan": rera_record.get("builder_pan"),
                "new_owner_wallet": seller_wallet,
                "transaction_signature": f"MINT-ASA-{asset_id}"
            }
            print(f"[DB] Inserting into property_ownership_history. Payload: {history_data}")
            res_history = supabase.table("property_ownership_history").insert(history_data).execute()
            print(f"[DB] property_ownership_history response: {res_history}")
            
        except Exception as e:
            print(f"[DB ERROR] Failed to insert DB records for ASA {asset_id}. Exception: {e}")
            import traceback
            traceback.print_exc()
            raise ValueError(f"Failed to insert database records for Token {asset_id}: {str(e)}")

    # 4. Mark rera_record as minted
    supabase.table("rera_records").update({"is_token_generated": True}).eq("reraid", rera_id).execute()

    return {
        "success": True,
        "asset_ids": asset_ids
    }
