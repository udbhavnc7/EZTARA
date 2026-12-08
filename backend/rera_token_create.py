"""
rera_token_create.py
─────────────────────
1.  Fetch RERA (flats) or RTC (land) records from Supabase.
2.  Pin property metadata and documents to IPFS via Pinata.
3.  Create Algorand Standard Assets (ASAs) with ARC-3 metadata.
4.  Transfer ASAs into the seller's wallet after Pera Wallet opt-in.
"""

import hashlib
import os
from datetime import datetime, timezone
from typing import Any, Optional

import requests
from algosdk import account, encoding, mnemonic, transaction
from algosdk.v2client import algod
from supabase import Client, create_client

# ──────────────────────────────────────────────
#  CONFIG  (all read from env / .env)
# ──────────────────────────────────────────────
SUPABASE_URL: str = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_KEY: str = (
    os.environ.get("SUPABASE_SERVICE_KEY")
    or os.environ.get("SUPABASE_KEY")
    or ""
).strip()
PINATA_API_KEY: str = os.environ.get("PINATA_API_KEY", "").strip()
PINATA_SECRET: str = os.environ.get("PINATA_SECRET_API_KEY", "").strip()
ALGOD_ADDRESS: str = (
    os.environ.get("ALGOD_ADDRESS")
    or os.environ.get("ALGOD_SERVER")
    or "https://testnet-api.algonode.cloud"
).strip()
ALGOD_TOKEN: str = os.environ.get("ALGOD_TOKEN", "").strip()
CREATOR_MNEMONIC: str = os.environ.get("CREATOR_MNEMONIC", "").strip()

supabase: Optional[Client] = (
    create_client(SUPABASE_URL, SUPABASE_KEY) if SUPABASE_URL and SUPABASE_KEY else None
)
algod_client = algod.AlgodClient(ALGOD_TOKEN, ALGOD_ADDRESS)

if CREATOR_MNEMONIC:
    CREATOR_SK = mnemonic.to_private_key(CREATOR_MNEMONIC)
    CREATOR_ADDR = account.address_from_private_key(CREATOR_SK)
else:
    CREATOR_SK = None
    CREATOR_ADDR = None

PINATA_PIN_URL = "https://api.pinata.cloud/pinning/pinJSONToIPFS"
PINATA_FILE_URL = "https://api.pinata.cloud/pinning/pinFileToIPFS"
DEFAULT_PROPERTY_IMAGE_IPFS = (
    "ipfs://bafybeifx7yeb55armcsxwwitkymga5xf53dxiarykms3ywewcvfzzkbbwm"
)


def _require_supabase() -> Client:
    if supabase is None:
        raise RuntimeError(
            "Supabase is not configured. Set SUPABASE_URL and SUPABASE_SERVICE_KEY in backend/.env."
        )
    return supabase


def _require_creator() -> tuple[str, str]:
    if not CREATOR_SK or not CREATOR_ADDR:
        raise RuntimeError(
            "CREATOR_MNEMONIC is not configured in backend/.env."
        )
    return CREATOR_SK, CREATOR_ADDR


def safe_db_insert(table: str, payload: dict[str, Any], optional_cols: tuple[str, ...] = ("ipfs_hash",)):
    """Insert into Supabase table, retrying without optional columns if DB lacks them."""
    db = _require_supabase()
    try:
        return db.table(table).insert(payload).execute()
    except Exception as exc:
        err_msg = str(exc).lower()
        stripped = {k: v for k, v in payload.items() if k not in optional_cols}
        if stripped != payload and any(col in err_msg for col in optional_cols):
            return db.table(table).insert(stripped).execute()
        raise


def safe_db_update(
    table: str,
    match_col: str,
    match_val: Any,
    updates: dict[str, Any],
    optional_cols: tuple[str, ...] = (
        "ipfs_hash",
        "lock_token_txid",
        "lock_payment_txid",
        "settle_txid",
        "offchain_txid",
    ),
):
    """Update Supabase table, retrying without optional columns if DB lacks them."""
    db = _require_supabase()
    try:
        return db.table(table).update(updates).eq(match_col, match_val).execute()
    except Exception as exc:
        err_msg = str(exc).lower()
        stripped = {k: v for k, v in updates.items() if k not in optional_cols}
        if stripped != updates and any(col in err_msg for col in optional_cols):
            if not stripped:
                return None
            return db.table(table).update(stripped).eq(match_col, match_val).execute()
        raise


def get_account_algo_balance(wallet_address: str) -> float:
    """Return live ALGO balance for a wallet from Algod (0.0 on network error)."""
    if not wallet_address:
        return 0.0
    try:
        info = algod_client.account_info(wallet_address)
        return round(float(info.get("amount", 0)) / 1_000_000, 4)
    except Exception:
        return 0.0


def verify_wallet_holds_asset(wallet_address: str, asset_id: int) -> bool:
    """Return True if wallet holds at least 1 unit of asset_id on Algorand."""
    try:
        info = algod_client.account_asset_info(wallet_address, int(asset_id))
        holding = info.get("asset-holding", {})
        return int(holding.get("amount", 0)) >= 1
    except Exception:
        return False


# ──────────────────────────────────────────────
#  1 ▸ SUPABASE – fetch RERA / RTC rows
# ──────────────────────────────────────────────
def fetch_rera_record(rera_id: str) -> dict[str, Any]:
    """Fetch a RERA record from Supabase."""
    db = _require_supabase()
    res = db.table("rera_records").select("*").eq("reraid", rera_id).execute()
    if not res.data:
        raise ValueError(f"RERA ID {rera_id} not found in database.")
    return res.data[0]


def fetch_rtc_record(identifier: str) -> dict[str, Any]:
    """Fetch an RTC land record by rtc_number or survey_number."""
    db = _require_supabase()
    res = db.table("rtc_records").select("*").eq("rtc_number", identifier).execute()
    if res.data:
        return res.data[0]
    res_srv = db.table("rtc_records").select("*").eq("survey_number", identifier).execute()
    if res_srv.data:
        return res_srv.data[0]
    raise ValueError(f"Land record for RTC / Survey '{identifier}' not found in database.")


# ──────────────────────────────────────────────
#  2 ▸ PINATA – pin JSON & files to IPFS
# ──────────────────────────────────────────────
def _pin_json_to_ipfs(metadata_payload: dict[str, Any], pin_name: str) -> str:
    """Pin an ARC-3 JSON payload to IPFS via Pinata and return its CID."""
    if not PINATA_API_KEY or not PINATA_SECRET or PINATA_API_KEY.startswith("your-"):
        raise RuntimeError(
            "Pinata API keys are not configured. Set PINATA_API_KEY and PINATA_SECRET_API_KEY in backend/.env."
        )
    headers = {
        "pinata_api_key": PINATA_API_KEY,
        "pinata_secret_api_key": PINATA_SECRET,
        "Content-Type": "application/json",
    }
    body = {
        "pinataContent": metadata_payload,
        "pinataMetadata": {"name": pin_name},
    }
    resp = requests.post(PINATA_PIN_URL, json=body, headers=headers, timeout=30)
    resp.raise_for_status()
    return resp.json()["IpfsHash"]


def pin_file_to_ipfs(file_bytes: bytes, filename: str, content_type: str = "application/octet-stream") -> dict[str, str]:
    """Pin an uploaded ownership document to IPFS via Pinata."""
    if not PINATA_API_KEY or not PINATA_SECRET or PINATA_API_KEY.startswith("your-"):
        raise RuntimeError(
            "Pinata API keys are not configured. Set PINATA_API_KEY and PINATA_SECRET_API_KEY in backend/.env."
        )
    headers = {
        "pinata_api_key": PINATA_API_KEY,
        "pinata_secret_api_key": PINATA_SECRET,
    }
    files = {"file": (filename, file_bytes, content_type)}
    resp = requests.post(PINATA_FILE_URL, files=files, headers=headers, timeout=60)
    resp.raise_for_status()
    ipfs_hash = resp.json()["IpfsHash"]
    return {
        "ipfs_hash": ipfs_hash,
        "ipfs_url": f"https://gateway.pinata.cloud/ipfs/{ipfs_hash}",
    }


def pin_metadata_to_ipfs(record: dict[str, Any], doc_url: str = "") -> str:
    """Pin a RERA flat project record as ARC-3 JSON to IPFS via Pinata."""
    metadata_payload = {
        "standard": "arc3",
        "name": f"EZTARA-{record['reraid']}",
        "description": (
            f"Tokenised real-estate asset registered under RERA ID {record['reraid']}"
        ),
        "image": DEFAULT_PROPERTY_IMAGE_IPFS,
        "image_mimetype": "image/png",
        "properties": {
            "property_type": "flat",
            "reraid": record["reraid"],
            "flat_name": record.get("flat_name", ""),
            "owner_name": record.get("builder_name", ""),
            "owner_pan": record.get("builder_pan", ""),
            "location": {
                "district": record.get("location_district", ""),
                "taluk": record.get("location_taluk", ""),
                "village": record.get("location_village", ""),
            },
            "area_sqft": str(record.get("area_sqft", "")),
            "encumbrance_status": record.get("encumbrance_status", "clear"),
            "raw_doc_url": doc_url or record.get("raw_doc_url", "") or "",
            "no_of_flats": int(record.get("no_of_flats", 1)),
        },
        "pinned_at": datetime.now(timezone.utc).isoformat(),
    }
    return _pin_json_to_ipfs(metadata_payload, f"rera-{record['reraid']}")


def pin_land_metadata_to_ipfs(record: dict[str, Any], doc_url: str = "") -> str:
    """Pin an RTC land record as ARC-3 JSON to IPFS via Pinata."""
    metadata_payload = {
        "standard": "arc3",
        "name": f"EZTARA-LAND-{record['rtc_number']}",
        "description": (
            f"Tokenised {record.get('land_type', 'Land')} parcel under RTC {record['rtc_number']} "
            f"(Survey {record.get('survey_number', '')})"
        ),
        "image": DEFAULT_PROPERTY_IMAGE_IPFS,
        "image_mimetype": "image/png",
        "properties": {
            "property_type": "land",
            "rtc_number": record["rtc_number"],
            "survey_number": record.get("survey_number", ""),
            "land_type": record.get("land_type", ""),
            "owner_name": record.get("owner_name", ""),
            "owner_pan": record.get("owner_pan", ""),
            "location": {
                "district": record.get("location_district", ""),
                "taluk": record.get("location_taluk", ""),
                "hobli": record.get("location_hobli", ""),
                "village": record.get("location_village", ""),
            },
            "area_acres": str(record.get("area_acres", "")),
            "encumbrance_status": record.get("encumbrance_status", "clear"),
            "raw_doc_url": doc_url or record.get("raw_doc_url", "") or "",
        },
        "pinned_at": datetime.now(timezone.utc).isoformat(),
    }
    return _pin_json_to_ipfs(metadata_payload, f"rtc-{record['rtc_number']}")


# ──────────────────────────────────────────────
#  3 ▸ ALGORAND – create ASAs + transfer
# ──────────────────────────────────────────────
def _wait_for_confirmation(txid: str, timeout: int = 10) -> dict[str, Any]:
    """Block until the txn is confirmed or times out."""
    try:
        return transaction.wait_for_confirmation(algod_client, txid, timeout)
    except Exception as exc:
        raise RuntimeError(f"Txn {txid} failed confirmation: {exc}") from exc


def _create_property_asa(asset_name: str, ipfs_url: str, metadata_hash: bytes) -> int:
    """Create a single indivisible ARC-3 ASA on Algorand and return its asset ID."""
    creator_sk, creator_addr = _require_creator()
    params = algod_client.suggested_params()
    create_txn = transaction.AssetConfigTxn(
        sender=creator_addr,
        sp=params,
        total=1,
        decimals=0,
        default_frozen=False,
        unit_name="EZTARA",
        asset_name=asset_name[:32],
        url=ipfs_url,
        metadata_hash=metadata_hash,
        manager=creator_addr,
        reserve=creator_addr,
        freeze=creator_addr,
        clawback=creator_addr,
        strict_empty_address_check=False,
    )
    signed_create = create_txn.sign(creator_sk)
    create_txid = algod_client.send_transaction(signed_create)
    result = _wait_for_confirmation(create_txid)
    return int(result["asset-index"])


def _build_optin_b64(wallet: str, asset_id: int) -> str:
    params = algod_client.suggested_params()
    opt_in_txn = transaction.AssetTransferTxn(
        sender=wallet,
        sp=params,
        receiver=wallet,
        amt=0,
        index=asset_id,
    )
    return encoding.msgpack_encode(opt_in_txn)


def initiate_tokenise(
    rera_id: str,
    seller_wallet: str,
    price: float = 0.0,
    doc_url: str = "",
    selected_flats: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Step 1 Pipeline (Flats / RERA):
      fetch RERA -> pin IPFS -> create ASAs -> build unsigned opt-in txns.
    """
    record = fetch_rera_record(rera_id)
    ipfs_hash = pin_metadata_to_ipfs(record, doc_url=doc_url)

    all_flats = [str(f) for f in (record.get("flat_numbers") or [])]
    if selected_flats:
        target_flats = [str(f) for f in selected_flats if str(f) in all_flats]
        if not target_flats:
            raise ValueError("Selected flat number(s) not found in RERA record.")
    elif all_flats:
        target_flats = all_flats
    else:
        total_fallback = max(1, int(record.get("no_of_flats", 1)))
        target_flats = [str(i) for i in range(1, total_fallback + 1)]

    # Exclude flats already minted for this RERA ID
    db = _require_supabase()
    existing_apts = (
        db.table("apartment_records")
        .select("flatno")
        .eq("reraid", rera_id)
        .eq("is_token_minted", True)
        .execute()
    )
    minted_set = {str(row["flatno"]) for row in (existing_apts.data or [])}
    flats_to_mint = [f for f in target_flats if f not in minted_set]
    if not flats_to_mint:
        raise ValueError("Selected flat(s) have already been minted for this RERA ID.")

    created_assets = []
    unsigned_opt_in_txns_b64 = []
    ipfs_url = f"ipfs://{ipfs_hash}#arc3"
    metadata_hash = hashlib.sha256(ipfs_url.encode()).digest()

    for idx, flatno in enumerate(flats_to_mint, start=1):
        suffix = f"-F{flatno}"
        arc3_tag = "@arc3"
        prefix = "EZTARA-"
        max_rera_len = max(1, 32 - len(prefix) - len(suffix) - len(arc3_tag))
        short_rera = rera_id[-max_rera_len:] if len(rera_id) > max_rera_len else rera_id
        final_asset_name = f"{prefix}{short_rera}{suffix}{arc3_tag}"

        asset_id = _create_property_asa(final_asset_name, ipfs_url, metadata_hash)
        created_assets.append({"asset_id": asset_id, "flat_index": idx, "flat_no": flatno})
        unsigned_opt_in_txns_b64.append(_build_optin_b64(seller_wallet, asset_id))

    return {
        "property_type": "flat",
        "rera_id": rera_id,
        "seller_wallet": seller_wallet,
        "price": price,
        "ipfs_hash": ipfs_hash,
        "ipfs_url": f"https://gateway.pinata.cloud/ipfs/{ipfs_hash}",
        "doc_url": doc_url or record.get("raw_doc_url", "") or "",
        "no_of_flats": len(flats_to_mint),
        "flat_numbers": flats_to_mint,
        "assets": created_assets,
        "unsigned_txns": unsigned_opt_in_txns_b64,
    }


def complete_tokenise(
    seller_wallet: str,
    signed_txns_b64: list[str],
    asset_ids: list[int],
    rera_id: str,
    price: float,
    expiry_days: int = 7,
    ipfs_hash: str = "",
    doc_url: str = "",
    flat_numbers: Optional[list[str]] = None,
) -> dict[str, Any]:
    """
    Step 2 Pipeline (Flats / RERA):
      submit signed opt-in txns -> transfer from creator -> save apartment_records, listings & history.
    """
    db = _require_supabase()
    creator_sk, creator_addr = _require_creator()

    res_rera = db.table("rera_records").select("*").eq("reraid", rera_id).execute()
    if not res_rera.data:
        raise ValueError(f"RERA ID {rera_id} not found in database.")
    rera_record = res_rera.data[0]

    # 1. Submit the user-signed opt-in transactions
    try:
        for signed_b64 in signed_txns_b64:
            txid = algod_client.send_raw_transaction(signed_b64)
            _wait_for_confirmation(txid)
    except Exception as exc:
        raise ValueError(f"Failed to opt-in from signed txns: {exc}") from exc

    all_record_flats = [str(f) for f in (rera_record.get("flat_numbers") or [])]
    resolved_flats = (
        [str(f) for f in flat_numbers]
        if flat_numbers and len(flat_numbers) == len(asset_ids)
        else [
            all_record_flats[i] if i < len(all_record_flats) else str(i + 1)
            for i in range(len(asset_ids))
        ]
    )

    total_project_flats = max(1, int(rera_record.get("no_of_flats") or len(asset_ids) or 1))
    area_sqft = float(rera_record.get("area_sqft", 0)) / total_project_flats
    listing_ids = []

    # 2. Transfer ASAs from Creator to Seller and record in DB
    for i, asset_id in enumerate(asset_ids):
        params = algod_client.suggested_params()
        xfer_txn = transaction.AssetTransferTxn(
            sender=creator_addr,
            sp=params,
            receiver=seller_wallet,
            amt=1,
            index=int(asset_id),
        )
        stxn_xfer = xfer_txn.sign(creator_sk)
        txid_xfer = algod_client.send_transaction(stxn_xfer)
        _wait_for_confirmation(txid_xfer)

        flatno = resolved_flats[i]
        flatname = rera_record.get("flat_name") or rera_record.get("builder_name")
        property_name = f"{flatname} - Flat {flatno}"

        apt_data = {
            "reraid": rera_id,
            "flatname": flatname,
            "flatno": flatno,
            "flat_owner_name": rera_record.get("builder_name"),
            "flat_owner_pan": rera_record.get("builder_pan"),
            "flat_owner_wallet": seller_wallet,
            "location_district": rera_record.get("location_district"),
            "location_taluk": rera_record.get("location_taluk"),
            "location_village": rera_record.get("location_village"),
            "area_sqft": area_sqft,
            "encumbrance_status": rera_record.get("encumbrance_status", "clear"),
            "raw_doc_url": doc_url or rera_record.get("raw_doc_url"),
            "ipfs_hash": ipfs_hash or None,
            "token_id": int(asset_id),
            "is_token_minted": True,
        }
        res_apt = safe_db_insert("apartment_records", apt_data)
        flat_id = res_apt.data[0]["flat_id"]

        listing_data = {
            "property_type": "flat",
            "flat_id": flat_id,
            "property_name": property_name,
            "rera_id": rera_id,
            "token_id": int(asset_id),
            "seller_wallet": seller_wallet,
            "price": float(price),
            "status": "listed",
            "expiry_days": int(expiry_days),
            "ipfs_hash": ipfs_hash or None,
        }
        res_listing = safe_db_insert("property_listings", listing_data)
        listing_ids.append(res_listing.data[0]["id"])

        history_data = {
            "property_type": "flat",
            "flat_id": flat_id,
            "property_name": property_name,
            "new_owner_name": rera_record.get("builder_name"),
            "new_owner_pan": rera_record.get("builder_pan"),
            "new_owner_wallet": seller_wallet,
            "transaction_signature": txid_xfer or f"MINT-ASA-{asset_id}",
        }
        db.table("property_ownership_history").insert(history_data).execute()

    # Check if all flats in RERA record have now been minted
    if all_record_flats:
        minted_rows = (
            db.table("apartment_records")
            .select("flatno")
            .eq("reraid", rera_id)
            .eq("is_token_minted", True)
            .execute()
        )
        minted_nos = {str(r["flatno"]) for r in (minted_rows.data or [])}
        all_done = all(f in minted_nos for f in all_record_flats)
    else:
        all_done = True

    if all_done:
        db.table("rera_records").update({"is_token_generated": True}).eq("reraid", rera_id).execute()
    if doc_url:
        db.table("rera_records").update({"raw_doc_url": doc_url}).eq("reraid", rera_id).execute()

    return {
        "success": True,
        "asset_ids": asset_ids,
        "listing_ids": listing_ids,
    }


def initiate_tokenise_land(
    rtc_or_survey: str,
    seller_wallet: str,
    price: float = 0.0,
    doc_url: str = "",
) -> dict[str, Any]:
    """
    Step 1 Pipeline (Land / RTC):
      fetch RTC -> pin IPFS -> create 1 ASA -> build unsigned opt-in txn.
    """
    record = fetch_rtc_record(rtc_or_survey)
    if record.get("is_token_minted"):
        raise ValueError("Token has already been minted for this land parcel.")

    ipfs_hash = pin_land_metadata_to_ipfs(record, doc_url=doc_url)
    ipfs_url = f"ipfs://{ipfs_hash}#arc3"
    metadata_hash = hashlib.sha256(ipfs_url.encode()).digest()

    rtc_num = record["rtc_number"]
    arc3_tag = "@arc3"
    prefix = "EZTARA-L-"
    max_len = max(1, 32 - len(prefix) - len(arc3_tag))
    short_rtc = rtc_num[-max_len:] if len(rtc_num) > max_len else rtc_num
    asset_name = f"{prefix}{short_rtc}{arc3_tag}"

    asset_id = _create_property_asa(asset_name, ipfs_url, metadata_hash)
    optin_b64 = _build_optin_b64(seller_wallet, asset_id)

    return {
        "property_type": "land",
        "rtc_number": rtc_num,
        "survey_number": record.get("survey_number", ""),
        "seller_wallet": seller_wallet,
        "price": price,
        "ipfs_hash": ipfs_hash,
        "ipfs_url": f"https://gateway.pinata.cloud/ipfs/{ipfs_hash}",
        "doc_url": doc_url or record.get("raw_doc_url", "") or "",
        "no_of_flats": 1,
        "assets": [{"asset_id": asset_id, "flat_index": 1}],
        "unsigned_txns": [optin_b64],
    }


def complete_tokenise_land(
    seller_wallet: str,
    signed_txns_b64: list[str],
    asset_id: int,
    rtc_number: str,
    price: float,
    expiry_days: int = 7,
    ipfs_hash: str = "",
    doc_url: str = "",
) -> dict[str, Any]:
    """
    Step 2 Pipeline (Land / RTC):
      submit signed opt-in txn -> transfer from creator -> update rtc_records, listing & history.
    """
    db = _require_supabase()
    creator_sk, creator_addr = _require_creator()
    record = fetch_rtc_record(rtc_number)
    rtc_key = record["rtc_number"]

    try:
        for signed_b64 in signed_txns_b64:
            txid = algod_client.send_raw_transaction(signed_b64)
            _wait_for_confirmation(txid)
    except Exception as exc:
        raise ValueError(f"Failed to opt-in from signed txn: {exc}") from exc

    params = algod_client.suggested_params()
    xfer_txn = transaction.AssetTransferTxn(
        sender=creator_addr,
        sp=params,
        receiver=seller_wallet,
        amt=1,
        index=int(asset_id),
    )
    stxn_xfer = xfer_txn.sign(creator_sk)
    txid_xfer = algod_client.send_transaction(stxn_xfer)
    _wait_for_confirmation(txid_xfer)

    property_name = (
        f"{record.get('land_type', 'Land')} Land — {record.get('location_village', '')} "
        f"({record.get('survey_number') or rtc_key})"
    )

    rtc_updates: dict[str, Any] = {
        "owner_wallet": seller_wallet,
        "token_id": int(asset_id),
        "is_token_minted": True,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if ipfs_hash:
        rtc_updates["ipfs_hash"] = ipfs_hash
    if doc_url:
        rtc_updates["raw_doc_url"] = doc_url

    safe_db_update("rtc_records", "rtc_number", rtc_key, rtc_updates)

    listing_data = {
        "property_type": "land",
        "rtc_number": rtc_key,
        "property_name": property_name,
        "token_id": int(asset_id),
        "seller_wallet": seller_wallet,
        "price": float(price),
        "status": "listed",
        "expiry_days": int(expiry_days),
        "ipfs_hash": ipfs_hash or None,
    }
    res_listing = safe_db_insert("property_listings", listing_data)

    history_data = {
        "property_type": "land",
        "rtc_number": rtc_key,
        "property_name": property_name,
        "new_owner_name": record.get("owner_name"),
        "new_owner_pan": record.get("owner_pan"),
        "new_owner_wallet": seller_wallet,
        "transaction_signature": txid_xfer or f"MINT-ASA-{asset_id}",
    }
    db.table("property_ownership_history").insert(history_data).execute()

    return {
        "success": True,
        "asset_ids": [int(asset_id)],
        "listing_ids": [res_listing.data[0]["id"]],
    }
