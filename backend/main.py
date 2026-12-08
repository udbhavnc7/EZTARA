"""
main.py  –  Flask REST API for Tock-IT Real Estate Tokenisation Platform
"""

import os
import random
import re
import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from typing import Any, Optional

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS

# Load .env BEFORE importing modules that read os.environ
basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(basedir, ".env"))

from escrow_service import (  # noqa: E402
    build_lock_payment_txn_b64,
    build_lock_token_txn_b64,
    cancel_pending_escrow,
    create_escrow_contract,
    expire_escrow,
    get_escrow_details,
    settle_offchain,
    submit_signed_lock,
)
from rera_token_create import (  # noqa: E402
    _require_supabase,
    algod_client,
    complete_tokenise,
    complete_tokenise_land,
    fetch_rera_record,
    fetch_rtc_record,
    get_account_algo_balance,
    initiate_tokenise,
    initiate_tokenise_land,
    pin_file_to_ipfs,
    safe_db_insert,
    verify_wallet_holds_asset,
)

app = Flask(__name__)
CORS(app)

PAN_REGEX = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
OTP_EXPIRY_MINUTES = 10


# ──────────────────────────────────────────────
#  HELPERS
# ──────────────────────────────────────────────
def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _mask_pan(pan: Optional[str]) -> str:
    if not pan or len(pan) < 6:
        return "****"
    return f"{pan[:2]}*****{pan[-2:]}"


def _derive_property_title(listing: dict[str, Any]) -> str:
    if listing.get("property_name"):
        return listing["property_name"]
    apt = listing.get("apartment_records") or {}
    rtc = listing.get("rtc_records") or {}
    rera = listing.get("rera_records") or {}
    if apt.get("flatname"):
        return f"{apt['flatname']} - Flat {apt.get('flatno', '')}".strip()
    if rtc.get("rtc_number"):
        return (
            f"{rtc.get('land_type', 'Land')} Land — {rtc.get('location_village', 'Unknown')} "
            f"({rtc.get('survey_number') or rtc['rtc_number']})"
        )
    if rera.get("location_village"):
        return f"Property in {rera['location_village']}"
    return "Tokenized Property"


def _normalize_listing(listing: dict[str, Any], verified_wallets: Optional[set[str]] = None) -> dict[str, Any]:
    token_id = listing.get("token_id")
    if token_id is None:
        token_id = listing.get("asset_id")
    apt = listing.get("apartment_records") or {}
    rtc = listing.get("rtc_records") or {}
    ipfs_hash = listing.get("ipfs_hash") or apt.get("ipfs_hash") or rtc.get("ipfs_hash") or ""
    out = dict(listing)
    out["token_id"] = token_id
    out["asset_id"] = token_id
    out["property_name"] = _derive_property_title(listing)
    out["ipfs_hash"] = ipfs_hash
    if verified_wallets is not None:
        out["owner_kyc_verified"] = listing.get("seller_wallet") in verified_wallets
    return out


def _normalize_escrow(escrow: dict[str, Any]) -> dict[str, Any]:
    out = dict(escrow)
    out.pop("escrow_mnemonic", None)
    token_id = out.get("token_id") if out.get("token_id") is not None else out.get("asset_id")
    out["token_id"] = token_id
    out["asset_id"] = token_id
    listing = out.get("property_listings")
    if isinstance(listing, dict):
        out["property_title"] = _derive_property_title(listing)
        out["property"] = _normalize_listing(listing)
    return out


def _get_verified_user(wallet_address: str) -> dict[str, Any]:
    db = _require_supabase()
    res = db.table("users").select("*").eq("wallet_address", wallet_address).execute()
    if not res.data or not res.data[0].get("verified") or not res.data[0].get("pan_number"):
        raise PermissionError("Your account has not completed KYC verification. Complete KYC first.")
    return res.data[0]


def _check_pan_ownership(wallet_address: str, expected_pan: str) -> dict[str, Any]:
    user = _get_verified_user(wallet_address)
    user_pan = user["pan_number"].strip().upper()
    record_pan = (expected_pan or "").strip().upper()
    if user_pan != record_pan:
        raise PermissionError(
            "This property does not belong to you. Your PAN does not match the registered owner PAN."
        )
    return user


# ──────────────────────────────────────────────
#  FILE UPLOAD (IPFS)
# ──────────────────────────────────────────────
@app.route("/api/upload-doc", methods=["POST"])
def upload_doc():
    """Pin an uploaded property document (PDF / image) to IPFS via Pinata."""
    if "file" not in request.files:
        return jsonify({"success": False, "error": "No file part in request"}), 400
    f = request.files["file"]
    if not f.filename:
        return jsonify({"success": False, "error": "Empty filename"}), 400

    try:
        file_bytes = f.read()
        if not file_bytes:
            return jsonify({"success": False, "error": "Uploaded file is empty"}), 400
        if len(file_bytes) > 10 * 1024 * 1024:
            return jsonify({"success": False, "error": "File exceeds 10 MB limit"}), 400

        pinned = pin_file_to_ipfs(
            file_bytes,
            f.filename,
            f.content_type or "application/octet-stream",
        )
        return jsonify({"success": True, "data": pinned}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


# ──────────────────────────────────────────────
#  VERIFICATION & TOKENISATION (FLAT + LAND)
# ──────────────────────────────────────────────
@app.route("/api/verify", methods=["POST"])
def verify():
    """
    Verify a RERA flat project or RTC/Survey land record exists and the user owns it.
    Expects JSON body with:
      - property_type ("flat" | "land", defaults to "flat")
      - rera_id / identifier / rtc_number / survey_number (str)
      - seller_wallet (str)
    """
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    prop_type = (body.get("property_type") or "flat").strip().lower()
    identifier = (
        body.get("identifier")
        or body.get("rera_id")
        or body.get("rtc_number")
        or body.get("survey_number")
        or ""
    ).strip()
    seller_wallet = (body.get("seller_wallet") or "").strip()

    if not identifier:
        label = "rera_id" if prop_type == "flat" else "rtc_number or survey_number"
        return jsonify({"success": False, "error": f"{label} is required"}), 400

    try:
        db = _require_supabase()
        if prop_type == "land":
            record = fetch_rtc_record(identifier)
            if record.get("encumbrance_status") == "disputed":
                return jsonify({
                    "success": False,
                    "error": "This land parcel is marked as DISPUTED in government records and cannot be listed.",
                }), 400
            if seller_wallet:
                if record.get("is_token_minted"):
                    return jsonify({
                        "success": False,
                        "error": "Token has already been minted for this land parcel.",
                    }), 400
                _check_pan_ownership(seller_wallet, record.get("owner_pan", ""))

            enriched = dict(record)
            enriched["property_type"] = "land"
            return jsonify({"success": True, "data": enriched}), 200

        # Default: Flat / RERA
        record = fetch_rera_record(identifier)
        if record.get("encumbrance_status") == "disputed":
            return jsonify({
                "success": False,
                "error": "This RERA project is marked as DISPUTED in government records and cannot be listed.",
            }), 400

        all_flats = [str(f) for f in (record.get("flat_numbers") or [])]
        minted_rows = (
            db.table("apartment_records")
            .select("flatno")
            .eq("reraid", identifier)
            .eq("is_token_minted", True)
            .execute()
        )
        minted_flats = {str(r["flatno"]) for r in (minted_rows.data or [])}
        available_flats = [f for f in all_flats if f not in minted_flats]

        if seller_wallet:
            if record.get("is_token_generated") or (all_flats and not available_flats):
                return jsonify({
                    "success": False,
                    "error": "Tokens have already been minted for all flats under this RERA ID.",
                }), 400
            _check_pan_ownership(seller_wallet, record.get("builder_pan", ""))

        enriched = dict(record)
        enriched["property_type"] = "flat"
        enriched["owner_name"] = record.get("builder_name", "")
        enriched["available_flats"] = available_flats
        return jsonify({"success": True, "data": enriched}), 200

    except PermissionError as exc:
        return jsonify({"success": False, "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/tokenise", methods=["POST"])
def tokenise():
    """
    Tokenise a RERA flat project or RTC land parcel — Initiation step.
    """
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    prop_type = (body.get("property_type") or "flat").strip().lower()
    identifier = (
        body.get("identifier")
        or body.get("rera_id")
        or body.get("rtc_number")
        or body.get("survey_number")
        or ""
    ).strip()
    seller_wallet = (body.get("seller_wallet") or "").strip()
    doc_url = (body.get("doc_url") or "").strip()
    selected_flats = body.get("flat_numbers")

    try:
        price = float(body.get("price", 0))
    except (TypeError, ValueError):
        price = 0.0

    if not identifier:
        return jsonify({"success": False, "error": "Property identifier is required"}), 400
    if not seller_wallet:
        return jsonify({"success": False, "error": "seller_wallet is required"}), 400
    if price <= 0:
        return jsonify({"success": False, "error": "Asking price must be greater than 0 ALGO"}), 400

    try:
        if prop_type == "land":
            record = fetch_rtc_record(identifier)
            if record.get("is_token_minted"):
                return jsonify({"success": False, "error": "Token has already been minted for this land parcel."}), 400
            if record.get("encumbrance_status") == "disputed":
                return jsonify({"success": False, "error": "Disputed properties cannot be tokenised."}), 400
            _check_pan_ownership(seller_wallet, record.get("owner_pan", ""))
            result = initiate_tokenise_land(identifier, seller_wallet, price, doc_url=doc_url)
            return jsonify({"success": True, "data": result}), 201

        record = fetch_rera_record(identifier)
        if record.get("is_token_generated"):
            return jsonify({"success": False, "error": "Tokens have already been minted for this RERA ID."}), 400
        if record.get("encumbrance_status") == "disputed":
            return jsonify({"success": False, "error": "Disputed properties cannot be tokenised."}), 400
        _check_pan_ownership(seller_wallet, record.get("builder_pan", ""))

        result = initiate_tokenise(
            identifier,
            seller_wallet,
            price,
            doc_url=doc_url,
            selected_flats=selected_flats,
        )
        return jsonify({"success": True, "data": result}), 201

    except PermissionError as exc:
        return jsonify({"success": False, "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/tokenise-complete", methods=["POST"])
def tokenise_complete():
    """
    Complete tokenisation by submitting seller-signed opt-in txns,
    transferring ASAs to the seller, and persisting DB records.
    """
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    prop_type = (body.get("property_type") or "flat").strip().lower()
    seller_wallet = (body.get("seller_wallet") or "").strip()
    signed_txns = body.get("signed_txns", [])
    asset_ids = body.get("asset_ids", [])
    rera_id = (body.get("rera_id") or "").strip()
    rtc_number = (body.get("rtc_number") or body.get("identifier") or "").strip()
    ipfs_hash = (body.get("ipfs_hash") or "").strip()
    doc_url = (body.get("doc_url") or "").strip()
    flat_numbers = body.get("flat_numbers")

    try:
        price = float(body.get("price", 0))
        expiry_days = int(body.get("expiry_days", 7))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Invalid price or expiry_days"}), 400

    if not seller_wallet or not signed_txns or not asset_ids:
        return jsonify({"success": False, "error": "Missing required fields"}), 400

    try:
        if prop_type == "land":
            result = complete_tokenise_land(
                seller_wallet=seller_wallet,
                signed_txns_b64=signed_txns,
                asset_id=int(asset_ids[0]),
                rtc_number=rtc_number or rera_id,
                price=price,
                expiry_days=expiry_days,
                ipfs_hash=ipfs_hash,
                doc_url=doc_url,
            )
            return jsonify({"success": True, "data": result}), 200

        result = complete_tokenise(
            seller_wallet=seller_wallet,
            signed_txns_b64=signed_txns,
            asset_ids=asset_ids,
            rera_id=rera_id,
            price=price,
            expiry_days=expiry_days,
            ipfs_hash=ipfs_hash,
            doc_url=doc_url,
            flat_numbers=flat_numbers,
        )
        return jsonify({"success": True, "data": result}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


# ──────────────────────────────────────────────
#  LISTINGS & PORTFOLIO
# ──────────────────────────────────────────────
@app.route("/api/listings", methods=["GET"])
def get_listings():
    """
    Fetch marketplace property listings (defaults to active 'listed' & 'escrow' listings).
    Supports optional query params: status, type, q.
    """
    try:
        db = _require_supabase()
        status_filter = (request.args.get("status") or "").strip().lower()
        type_filter = (request.args.get("type") or "").strip().lower()
        q = (request.args.get("q") or "").strip().lower()

        query = db.table("property_listings").select(
            "*, rera_records(*), apartment_records(*), rtc_records(*)"
        )
        if status_filter and status_filter != "all":
            query = query.eq("status", status_filter)
        else:
            query = query.in_("status", ["listed", "escrow"])

        if type_filter in ("flat", "land"):
            query = query.eq("property_type", type_filter)

        response = query.order("created_at", desc=True).execute()
        rows = response.data or []

        wallets = list({r.get("seller_wallet") for r in rows if r.get("seller_wallet")})
        verified_wallets: set[str] = set()
        if wallets:
            users_res = (
                db.table("users")
                .select("wallet_address, verified")
                .in_("wallet_address", wallets)
                .execute()
            )
            verified_wallets = {
                u["wallet_address"] for u in (users_res.data or []) if u.get("verified")
            }

        normalized = [_normalize_listing(r, verified_wallets) for r in rows]
        if q:
            filtered = []
            for item in normalized:
                apt = item.get("apartment_records") or {}
                rtc = item.get("rtc_records") or {}
                rera = item.get("rera_records") or {}
                haystack = " ".join(
                    str(v or "")
                    for v in [
                        item.get("property_name"),
                        item.get("rera_id"),
                        item.get("rtc_number"),
                        item.get("token_id"),
                        apt.get("location_district"),
                        apt.get("location_village"),
                        rtc.get("location_district"),
                        rtc.get("location_village"),
                        rtc.get("survey_number"),
                        rera.get("location_district"),
                        rera.get("location_village"),
                    ]
                ).lower()
                if q in haystack:
                    filtered.append(item)
            normalized = filtered

        return jsonify({"success": True, "data": normalized}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/listings/<listing_id>", methods=["GET"])
def get_listing_detail(listing_id: str):
    """Fetch a single property listing by ID regardless of status, with ownership history."""
    try:
        db = _require_supabase()
        res = (
            db.table("property_listings")
            .select("*, rera_records(*), apartment_records(*), rtc_records(*)")
            .eq("id", listing_id)
            .execute()
        )
        if not res.data:
            return jsonify({"success": False, "error": "Property listing not found"}), 404

        row = res.data[0]
        seller_wallet = row.get("seller_wallet")
        verified_wallets: set[str] = set()
        if seller_wallet:
            u_res = (
                db.table("users")
                .select("wallet_address, verified")
                .eq("wallet_address", seller_wallet)
                .execute()
            )
            if u_res.data and u_res.data[0].get("verified"):
                verified_wallets.add(seller_wallet)

        item = _normalize_listing(row, verified_wallets)

        # Attach ownership history
        history_res = None
        if row.get("flat_id"):
            history_res = (
                db.table("property_ownership_history")
                .select("*")
                .eq("flat_id", row["flat_id"])
                .order("transfer_date", desc=True)
                .execute()
            )
        elif row.get("rtc_number"):
            history_res = (
                db.table("property_ownership_history")
                .select("*")
                .eq("rtc_number", row["rtc_number"])
                .order("transfer_date", desc=True)
                .execute()
            )
        item["ownership_history"] = history_res.data if history_res and history_res.data else []
        return jsonify({"success": True, "data": item}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/seller-properties/<wallet>", methods=["GET"])
def get_seller_properties(wallet: str):
    """Fetch all listings created by a specific seller wallet."""
    try:
        db = _require_supabase()
        response = (
            db.table("property_listings")
            .select("*, rera_records(*), apartment_records(*), rtc_records(*)")
            .eq("seller_wallet", wallet)
            .order("created_at", desc=True)
            .execute()
        )
        normalized = [_normalize_listing(r) for r in (response.data or [])]
        return jsonify({"success": True, "data": normalized}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/portfolio/<wallet>", methods=["GET"])
def get_wallet_portfolio(wallet: str):
    """
    Fetch all tokenized flats and land parcels currently owned by a wallet,
    along with their active listing status (so bought properties can be re-listed).
    """
    try:
        db = _require_supabase()
        apts = (
            db.table("apartment_records")
            .select("*")
            .eq("flat_owner_wallet", wallet)
            .eq("is_token_minted", True)
            .execute()
        ).data or []
        rtcs = (
            db.table("rtc_records")
            .select("*")
            .eq("owner_wallet", wallet)
            .eq("is_token_minted", True)
            .execute()
        ).data or []
        active_listings = (
            db.table("property_listings")
            .select("*")
            .eq("seller_wallet", wallet)
            .in_("status", ["listed", "escrow", "unlisted"])
            .execute()
        ).data or []

        listing_by_flat = {l["flat_id"]: l for l in active_listings if l.get("flat_id")}
        listing_by_rtc = {l["rtc_number"]: l for l in active_listings if l.get("rtc_number")}

        portfolio = []
        for apt in apts:
            active_l = listing_by_flat.get(apt["flat_id"])
            portfolio.append(
                {
                    "property_type": "flat",
                    "flat_id": apt["flat_id"],
                    "rera_id": apt.get("reraid"),
                    "property_name": f"{apt['flatname']} - Flat {apt['flatno']}",
                    "location_district": apt.get("location_district"),
                    "location_village": apt.get("location_village"),
                    "area": apt.get("area_sqft"),
                    "area_unit": "sqft",
                    "encumbrance_status": apt.get("encumbrance_status", "clear"),
                    "token_id": apt.get("token_id"),
                    "ipfs_hash": apt.get("ipfs_hash"),
                    "active_listing_id": active_l["id"] if active_l else None,
                    "active_listing_status": active_l["status"] if active_l else None,
                    "active_listing_price": active_l["price"] if active_l else None,
                }
            )
        for rtc in rtcs:
            active_l = listing_by_rtc.get(rtc["rtc_number"])
            portfolio.append(
                {
                    "property_type": "land",
                    "rtc_number": rtc["rtc_number"],
                    "survey_number": rtc.get("survey_number"),
                    "land_type": rtc.get("land_type"),
                    "property_name": (
                        f"{rtc.get('land_type', 'Land')} Land — {rtc.get('location_village', '')} "
                        f"({rtc.get('survey_number') or rtc['rtc_number']})"
                    ),
                    "location_district": rtc.get("location_district"),
                    "location_village": rtc.get("location_village"),
                    "area": rtc.get("area_acres"),
                    "area_unit": "acres",
                    "encumbrance_status": rtc.get("encumbrance_status", "clear"),
                    "token_id": rtc.get("token_id"),
                    "ipfs_hash": rtc.get("ipfs_hash"),
                    "active_listing_id": active_l["id"] if active_l else None,
                    "active_listing_status": active_l["status"] if active_l else None,
                    "active_listing_price": active_l["price"] if active_l else None,
                }
            )

        return jsonify({"success": True, "data": portfolio}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/relist-property", methods=["POST"])
def relist_property():
    """Allow the verified owner of an existing tokenized flat or land parcel to list it for resale."""
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    prop_type = (body.get("property_type") or "").strip().lower()
    seller_wallet = (body.get("seller_wallet") or "").strip()
    flat_id = (body.get("flat_id") or "").strip()
    rtc_number = (body.get("rtc_number") or "").strip()
    try:
        price = float(body.get("price", 0))
        expiry_days = int(body.get("expiry_days", 7))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Invalid price or expiry_days"}), 400

    if not seller_wallet or price <= 0 or expiry_days <= 0:
        return jsonify({"success": False, "error": "seller_wallet, positive price, and expiry_days are required"}), 400

    try:
        db = _require_supabase()
        user = _get_verified_user(seller_wallet)

        if prop_type == "flat" or flat_id:
            res = db.table("apartment_records").select("*").eq("flat_id", flat_id).execute()
            if not res.data:
                return jsonify({"success": False, "error": "Apartment record not found"}), 404
            apt = res.data[0]
            if apt.get("flat_owner_wallet") != seller_wallet:
                return jsonify({"success": False, "error": "You do not own this flat"}), 403
            if apt.get("flat_owner_pan", "").upper() != user["pan_number"].upper():
                return jsonify({"success": False, "error": "PAN mismatch with registered owner"}), 403
            if apt.get("encumbrance_status") == "disputed":
                return jsonify({"success": False, "error": "Disputed properties cannot be listed"}), 400

            token_id = int(apt["token_id"])
            # Prevent duplicate active listing
            existing = (
                db.table("property_listings")
                .select("id, status")
                .eq("flat_id", flat_id)
                .in_("status", ["listed", "escrow"])
                .execute()
            )
            if existing.data:
                return jsonify({"success": False, "error": "This flat already has an active listing or escrow"}), 400

            if not verify_wallet_holds_asset(seller_wallet, token_id):
                return jsonify({
                    "success": False,
                    "error": f"Wallet does not hold ASA #{token_id} on Algorand TestNet.",
                }), 400

            # Check frozen status (cannot transfer if Phase 3 fiat lock still frozen)
            try:
                info = algod_client.account_asset_info(seller_wallet, token_id)
                if info.get("asset-holding", {}).get("is-frozen"):
                    return jsonify({
                        "success": False,
                        "error": "Property token is still frozen awaiting off-chain UTR clearance.",
                    }), 400
            except Exception:
                pass

            listing_data = {
                "property_type": "flat",
                "flat_id": flat_id,
                "rera_id": apt.get("reraid"),
                "property_name": f"{apt['flatname']} - Flat {apt['flatno']}",
                "token_id": token_id,
                "seller_wallet": seller_wallet,
                "price": price,
                "status": "listed",
                "expiry_days": expiry_days,
                "ipfs_hash": apt.get("ipfs_hash"),
            }
            created = safe_db_insert("property_listings", listing_data)
            return jsonify({"success": True, "data": created.data[0]}), 201

        elif prop_type == "land" or rtc_number:
            rtc = fetch_rtc_record(rtc_number)
            if rtc.get("owner_wallet") != seller_wallet:
                return jsonify({"success": False, "error": "You do not own this land parcel"}), 403
            if rtc.get("owner_pan", "").upper() != user["pan_number"].upper():
                return jsonify({"success": False, "error": "PAN mismatch with registered owner"}), 403
            if rtc.get("encumbrance_status") == "disputed":
                return jsonify({"success": False, "error": "Disputed properties cannot be listed"}), 400

            token_id = int(rtc["token_id"])
            existing = (
                db.table("property_listings")
                .select("id, status")
                .eq("rtc_number", rtc["rtc_number"])
                .in_("status", ["listed", "escrow"])
                .execute()
            )
            if existing.data:
                return jsonify({"success": False, "error": "This land parcel already has an active listing or escrow"}), 400

            if not verify_wallet_holds_asset(seller_wallet, token_id):
                return jsonify({
                    "success": False,
                    "error": f"Wallet does not hold ASA #{token_id} on Algorand TestNet.",
                }), 400

            try:
                info = algod_client.account_asset_info(seller_wallet, token_id)
                if info.get("asset-holding", {}).get("is-frozen"):
                    return jsonify({
                        "success": False,
                        "error": "Property token is still frozen awaiting off-chain UTR clearance.",
                    }), 400
            except Exception:
                pass

            listing_data = {
                "property_type": "land",
                "rtc_number": rtc["rtc_number"],
                "property_name": (
                    f"{rtc.get('land_type', 'Land')} Land — {rtc.get('location_village', '')} "
                    f"({rtc.get('survey_number') or rtc['rtc_number']})"
                ),
                "token_id": token_id,
                "seller_wallet": seller_wallet,
                "price": price,
                "status": "listed",
                "expiry_days": expiry_days,
                "ipfs_hash": rtc.get("ipfs_hash"),
            }
            created = safe_db_insert("property_listings", listing_data)
            return jsonify({"success": True, "data": created.data[0]}), 201

        return jsonify({"success": False, "error": "Specify property_type ('flat' or 'land')"}), 400

    except PermissionError as exc:
        return jsonify({"success": False, "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/list-property", methods=["POST"])
def list_property():
    """Update a specific unlisted property to listed."""
    body = request.get_json(force=True, silent=True) or {}
    property_id = body.get("property_id")
    seller_wallet = body.get("seller_wallet")
    if not property_id:
        return jsonify({"success": False, "error": "Missing property_id"}), 400
    try:
        db = _require_supabase()
        cur = db.table("property_listings").select("*").eq("id", property_id).execute()
        if not cur.data:
            return jsonify({"success": False, "error": "Listing not found"}), 404
        listing = cur.data[0]
        if seller_wallet and listing["seller_wallet"] != seller_wallet:
            return jsonify({"success": False, "error": "Unauthorized"}), 403
        if listing["status"] in ("escrow", "sold"):
            return jsonify({"success": False, "error": f"Cannot list property in '{listing['status']}' state"}), 400
        response = (
            db.table("property_listings")
            .update({"status": "listed", "updated_at": _utc_now().isoformat()})
            .eq("id", property_id)
            .execute()
        )
        return jsonify({"success": True, "data": response.data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/unlist-property", methods=["POST"])
def unlist_property():
    """Temporarily unlist a listed property (cannot unlist while in escrow or sold)."""
    body = request.get_json(force=True, silent=True) or {}
    property_id = body.get("property_id")
    seller_wallet = body.get("seller_wallet")
    if not property_id:
        return jsonify({"success": False, "error": "Missing property_id"}), 400
    try:
        db = _require_supabase()
        cur = db.table("property_listings").select("*").eq("id", property_id).execute()
        if not cur.data:
            return jsonify({"success": False, "error": "Listing not found"}), 404
        listing = cur.data[0]
        if seller_wallet and listing["seller_wallet"] != seller_wallet:
            return jsonify({"success": False, "error": "Unauthorized"}), 403
        if listing["status"] != "listed":
            return jsonify({"success": False, "error": "Only active listed properties can be unlisted"}), 400
        try:
            response = (
                db.table("property_listings")
                .update({"status": "unlisted", "updated_at": _utc_now().isoformat()})
                .eq("id", property_id)
                .execute()
            )
        except Exception:
            # Fallback if older DB schema check constraint lacks 'unlisted'
            response = (
                db.table("property_listings")
                .update({"status": "cancelled", "updated_at": _utc_now().isoformat()})
                .eq("id", property_id)
                .execute()
            )
        return jsonify({"success": True, "data": response.data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/update-listing-price", methods=["POST"])
def update_listing_price():
    """Update asking price (and optional expiry_days) on a listed property."""
    body = request.get_json(force=True, silent=True) or {}
    property_id = body.get("property_id")
    seller_wallet = body.get("seller_wallet")
    try:
        price = float(body.get("price", 0))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Invalid price"}), 400
    if not property_id or price <= 0:
        return jsonify({"success": False, "error": "property_id and positive price required"}), 400
    try:
        db = _require_supabase()
        cur = db.table("property_listings").select("*").eq("id", property_id).execute()
        if not cur.data:
            return jsonify({"success": False, "error": "Listing not found"}), 404
        listing = cur.data[0]
        if seller_wallet and listing["seller_wallet"] != seller_wallet:
            return jsonify({"success": False, "error": "Unauthorized"}), 403
        if listing["status"] not in ("listed", "unlisted"):
            return jsonify({"success": False, "error": "Cannot edit price while in escrow or sold"}), 400

        updates: dict[str, Any] = {"price": price, "updated_at": _utc_now().isoformat()}
        if body.get("expiry_days") is not None:
            updates["expiry_days"] = max(1, int(body["expiry_days"]))
        response = db.table("property_listings").update(updates).eq("id", property_id).execute()
        return jsonify({"success": True, "data": response.data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


# ──────────────────────────────────────────────
#  BUY REQUESTS & ESCROW SYSTEM
# ──────────────────────────────────────────────
@app.route("/api/buy-request", methods=["POST"])
def create_buy_request():
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    listing_id = (body.get("listing_id") or "").strip()
    buyer_wallet = (body.get("buyer_wallet") or "").strip()
    if not listing_id or not buyer_wallet:
        return jsonify({"success": False, "error": "listing_id and buyer_wallet are required"}), 400

    try:
        amount = float(body.get("amount", 0))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "Invalid offer amount"}), 400
    if amount <= 0:
        return jsonify({"success": False, "error": "Offer amount must be positive"}), 400

    try:
        db = _require_supabase()
        buyer = _get_verified_user(buyer_wallet)

        listing_res = (
            db.table("property_listings")
            .select("*, rera_records(*), apartment_records(*), rtc_records(*)")
            .eq("id", listing_id)
            .single()
            .execute()
        )
        if not listing_res.data:
            return jsonify({"success": False, "error": "Listing not found"}), 404
        listing = listing_res.data

        if listing.get("status") != "listed":
            return jsonify({"success": False, "error": "Property is no longer available for buy requests"}), 400
        if listing.get("seller_wallet") == buyer_wallet:
            return jsonify({"success": False, "error": "You cannot submit a buy request on your own listing"}), 400

        # Prevent duplicate pending requests from same buyer on same listing
        existing_req = (
            db.table("buy_requests")
            .select("id")
            .eq("listing_id", listing_id)
            .eq("buyer_wallet", buyer_wallet)
            .eq("status", "pending")
            .execute()
        )
        if existing_req.data:
            return jsonify({"success": False, "error": "You already have a pending purchase request for this property"}), 409

        property_title = _derive_property_title(listing)
        req = (
            db.table("buy_requests")
            .insert(
                {
                    "listing_id": listing_id,
                    "property_title": property_title,
                    "buyer_wallet": buyer_wallet,
                    "buyer_name": body.get("buyer_name") or buyer.get("full_name") or "Anonymous",
                    "amount": amount,
                }
            )
            .execute()
        )
        return jsonify({"success": True, "data": req.data}), 201
    except PermissionError as exc:
        return jsonify({"success": False, "error": str(exc)}), 403
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/seller-requests/<wallet>", methods=["GET"])
def get_seller_requests(wallet: str):
    try:
        db = _require_supabase()
        listings = db.table("property_listings").select("id").eq("seller_wallet", wallet).execute()
        listing_ids = [l["id"] for l in (listings.data or [])]
        if not listing_ids:
            return jsonify({"success": True, "data": []}), 200

        reqs = (
            db.table("buy_requests")
            .select("*, property_listings(*, rera_records(*), apartment_records(*), rtc_records(*))")
            .in_("listing_id", listing_ids)
            .order("created_at", desc=True)
            .execute()
        )
        data = []
        for r in (reqs.data or []):
            listing = r.get("property_listings")
            if isinstance(listing, dict):
                r["property_title"] = _derive_property_title(listing)
            data.append(r)
        return jsonify({"success": True, "data": data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/buyer-requests/<wallet>", methods=["GET"])
def get_buyer_requests(wallet: str):
    try:
        db = _require_supabase()
        reqs = (
            db.table("buy_requests")
            .select("*, property_listings(*, rera_records(*), apartment_records(*), rtc_records(*))")
            .eq("buyer_wallet", wallet)
            .order("created_at", desc=True)
            .execute()
        )
        data = []
        for r in (reqs.data or []):
            listing = r.get("property_listings")
            if isinstance(listing, dict):
                r["property_title"] = _derive_property_title(listing)
            data.append(r)
        return jsonify({"success": True, "data": data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/decline-deal", methods=["POST"])
def decline_deal():
    """Seller declines/rejects a pending buy request."""
    body = request.get_json(force=True, silent=True) or {}
    req_id = body.get("request_id")
    if not req_id:
        return jsonify({"success": False, "error": "request_id is required"}), 400
    try:
        db = _require_supabase()
        req = db.table("buy_requests").select("*").eq("id", req_id).single().execute().data
        if not req:
            return jsonify({"success": False, "error": "Request not found"}), 404
        if req.get("status") != "pending":
            return jsonify({"success": False, "error": "Only pending requests can be declined"}), 400
        db.table("buy_requests").update({"status": "rejected", "updated_at": _utc_now().isoformat()}).eq(
            "id", req_id
        ).execute()
        return jsonify({"success": True}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/accept-deal", methods=["POST"])
def accept_deal():
    """
    Seller accepts a pending buy request.
    Prevents double-selling by validating listing is still 'listed', rejects competing pending requests,
    transitions listing to 'escrow', and deploys & funds the PyTeal LogicSig contract.
    """
    body = request.get_json(force=True, silent=True) or {}
    req_id = body.get("request_id")
    seller_wallet = body.get("seller_wallet")
    if not req_id:
        return jsonify({"success": False, "error": "request_id is required"}), 400

    try:
        db = _require_supabase()
        buy_req = db.table("buy_requests").select("*").eq("id", req_id).single().execute().data
        if not buy_req:
            return jsonify({"success": False, "error": "Buy request not found"}), 404
        if buy_req.get("status") != "pending":
            return jsonify({"success": False, "error": f"Request is already {buy_req.get('status')}"}), 400

        listing_id = buy_req["listing_id"]
        listing = db.table("property_listings").select("*").eq("id", listing_id).single().execute().data
        if not listing:
            return jsonify({"success": False, "error": "Property listing not found"}), 404
        if seller_wallet and listing["seller_wallet"] != seller_wallet:
            return jsonify({"success": False, "error": "Only the property owner can accept this deal"}), 403
        if listing.get("status") != "listed":
            return jsonify({"success": False, "error": "Property is already locked in escrow or sold"}), 409

        expiry_days = int(listing.get("expiry_days") or 7)
        token_id = int(listing.get("token_id") if listing.get("token_id") is not None else listing.get("asset_id"))
        now_iso = _utc_now().isoformat()

        # Deploy and fund Escrow LogicSig Contract on Algorand
        wallet_info = create_escrow_contract(
            buyer_addr=buy_req["buyer_wallet"],
            seller_addr=listing["seller_wallet"],
            asset_id=token_id,
            amount_algo=float(buy_req["amount"]),
        )

        # Mark accepted request, reject competing pending requests, lock listing
        db.table("buy_requests").update({"status": "accepted", "updated_at": now_iso}).eq("id", req_id).execute()
        db.table("buy_requests").update({"status": "rejected", "updated_at": now_iso}).eq(
            "listing_id", listing_id
        ).eq("status", "pending").neq("id", req_id).execute()
        db.table("property_listings").update({"status": "escrow", "updated_at": now_iso}).eq(
            "id", listing_id
        ).execute()

        esc = (
            db.table("escrows")
            .insert(
                {
                    "buy_request_id": req_id,
                    "property_id": listing_id,
                    "property_title": buy_req["property_title"],
                    "token_id": token_id,
                    "escrow_address": wallet_info["address"],
                    "seller_wallet": listing["seller_wallet"],
                    "buyer_wallet": buy_req["buyer_wallet"],
                    "amount": buy_req["amount"],
                    "expiry_days": expiry_days,
                }
            )
            .execute()
        )
        normalized = [_normalize_escrow(e) for e in (esc.data or [])]
        return jsonify({"success": True, "data": normalized}), 201
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrows/<wallet>", methods=["GET"])
def get_escrows(wallet: str):
    """Return all escrows where wallet is buyer or seller."""
    try:
        db = _require_supabase()
        escrows = (
            db.table("escrows")
            .select("*, property_listings(*, rera_records(*), apartment_records(*), rtc_records(*))")
            .or_(f"seller_wallet.eq.{wallet},buyer_wallet.eq.{wallet}")
            .order("created_at", desc=True)
            .execute()
        )
        data = [_normalize_escrow(e) for e in (escrows.data or [])]
        return jsonify({"success": True, "data": data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrow/detail/<id>", methods=["GET"])
def get_escrow_detail(id: str):
    try:
        db = _require_supabase()
        escrow = get_escrow_details(id)
        if escrow.get("property_id"):
            p_res = (
                db.table("property_listings")
                .select("*, rera_records(*), apartment_records(*), rtc_records(*)")
                .eq("id", escrow["property_id"])
                .execute()
            )
            if p_res.data:
                escrow["property_listings"] = p_res.data[0]
        return jsonify({"success": True, "data": _normalize_escrow(escrow)}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrow/build-lock-token-tx/<id>", methods=["GET"])
def build_lock_token_tx(id: str):
    """Build an unsigned ASA transfer transaction for the seller's Pera Wallet."""
    try:
        b64_msgpack = build_lock_token_txn_b64(id)
        return jsonify({"success": True, "data": b64_msgpack}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrow/build-lock-payment-tx/<id>", methods=["GET"])
def build_lock_payment_tx(id: str):
    """Build grouped unsigned ASA opt-in + ALGO payment txns for the buyer's Pera Wallet."""
    try:
        b64_list = build_lock_payment_txn_b64(id)
        return jsonify({"success": True, "data": b64_list}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrow/submit-signed-lock", methods=["POST"])
def submit_signed_lock_route():
    body = request.get_json(force=True, silent=True) or {}
    escrow_id = body.get("escrow_id")
    signed_b64 = body.get("signed_b64")
    lock_type = body.get("lock_type")

    if not escrow_id or not signed_b64 or not lock_type:
        return jsonify({"success": False, "error": "Missing fields"}), 400

    try:
        result = submit_signed_lock(escrow_id, signed_b64, lock_type)
        return jsonify({"success": True, "data": result}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrow/settle-offchain", methods=["POST"])
def finalize_settle_offchain():
    """Seller verifies UTR and unfreezes buyer's property token."""
    body = request.get_json(force=True, silent=True) or {}
    escrow_id = body.get("escrow_id")
    caller_wallet = body.get("caller_wallet")
    if not escrow_id:
        return jsonify({"success": False, "error": "escrow_id is required"}), 400
    try:
        txid = settle_offchain(escrow_id, caller_wallet=caller_wallet)
        return jsonify({"success": True, "data": {"txid": txid}}), 200
    except PermissionError as exc:
        return jsonify({"success": False, "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrow/expire", methods=["POST"])
def expire_escrow_route():
    body = request.get_json(force=True, silent=True) or {}
    escrow_id = body.get("escrow_id")
    caller_wallet = body.get("caller_wallet")
    if not escrow_id:
        return jsonify({"success": False, "error": "escrow_id is required"}), 400
    try:
        txid = expire_escrow(escrow_id, caller_wallet=caller_wallet)
        return jsonify({"success": True, "data": {"txid": txid}}), 200
    except PermissionError as exc:
        return jsonify({"success": False, "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrow/cancel", methods=["POST"])
def cancel_escrow_route():
    body = request.get_json(force=True, silent=True) or {}
    escrow_id = body.get("escrow_id")
    caller_wallet = body.get("caller_wallet")
    if not escrow_id:
        return jsonify({"success": False, "error": "escrow_id is required"}), 400
    try:
        cancel_pending_escrow(escrow_id, caller_wallet=caller_wallet)
        return jsonify({"success": True}), 200
    except PermissionError as exc:
        return jsonify({"success": False, "error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/escrow/upload-utr", methods=["POST"])
def upload_utr_route():
    body = request.get_json(force=True, silent=True) or {}
    escrow_id = body.get("escrow_id")
    utr_number = (body.get("utr_number") or "").strip()
    caller_wallet = body.get("caller_wallet")
    if not escrow_id or not utr_number:
        return jsonify({"success": False, "error": "escrow_id and utr_number are required"}), 400
    try:
        db = _require_supabase()
        escrow = get_escrow_details(escrow_id)
        if caller_wallet and caller_wallet != escrow["buyer_wallet"]:
            return jsonify({"success": False, "error": "Only the buyer can submit UTR details"}), 403
        if escrow.get("status") != "settled":
            return jsonify({"success": False, "error": "Atomic swap must be settled before uploading UTR"}), 400

        now_iso = _utc_now().isoformat()
        db.table("escrows").update(
            {
                "utr_number": utr_number,
                "utr_uploaded_at": now_iso,
                "updated_at": now_iso,
            }
        ).eq("id", escrow_id).execute()
        return jsonify({"success": True}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


# ──────────────────────────────────────────────
#  KYC / AUTHENTICATION LAYER
# ──────────────────────────────────────────────
def send_otp_email(to_email: str, otp_code: str) -> bool:
    """Send OTP via SMTP if configured, otherwise log to console."""
    smtp_server = os.getenv("SMTP_SERVER", "").strip()
    smtp_port = os.getenv("SMTP_PORT", "587").strip()
    smtp_user = (os.getenv("SMTP_USER") or os.getenv("SMTP_EMAIL") or "").strip()
    smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
    sender_email = (os.getenv("SMTP_SENDER") or smtp_user or "noreply@tockit.app").strip()

    subject = f"Tock-IT KYC OTP Verification Code: {otp_code}"
    body = f"""Hello,

Your 6-digit OTP verification code for Tock-IT Real Estate KYC is: {otp_code}

This code will expire in {OTP_EXPIRY_MINUTES} minutes. Do not share this OTP with anyone.

Best regards,
Tock-IT Team"""

    print(f"\n{'=' * 50}")
    print(f"[OTP SYSTEM] Attempting to send OTP: {otp_code}")
    print(f"[OTP SYSTEM] From: {sender_email} -> To: {to_email}")
    print(f"{'=' * 50}\n")

    if smtp_server and smtp_user and smtp_password:
        try:
            msg = MIMEText(body)
            msg["Subject"] = subject
            msg["From"] = sender_email
            msg["To"] = to_email

            with smtplib.SMTP(smtp_server, int(smtp_port)) as server:
                server.starttls()
                server.login(smtp_user, smtp_password)
                server.sendmail(sender_email, [to_email], msg.as_string())
            print(f"[KYC] OTP {otp_code} emailed to {to_email}")
            return True
        except Exception as exc:
            print(f"[KYC] Failed to send email via SMTP: {exc}")

    print(f"[MOCK EMAIL] To: {to_email} | OTP CODE: {otp_code}")
    return False


@app.route("/api/user/status/<wallet>", methods=["GET"])
def get_user_status(wallet: str):
    """Check if wallet is registered and verified; auto-insert if new; attach live ALGO balance."""
    try:
        db = _require_supabase()
        algo_balance = get_account_algo_balance(wallet)
        res = db.table("users").select("*").eq("wallet_address", wallet).execute()
        if not res.data:
            new_user = {
                "wallet_address": wallet,
                "full_name": "Anonymous User",
                "verified": False,
            }
            db.table("users").insert(new_user).execute()
            return jsonify({
                "success": True,
                "verified": False,
                "registered": True,
                "algo_balance": algo_balance,
                "user": {**new_user, "algo_balance": algo_balance},
            }), 200

        user_info = dict(res.data[0])
        user_info["algo_balance"] = algo_balance
        return jsonify({
            "success": True,
            "verified": user_info.get("verified", False),
            "registered": True,
            "algo_balance": algo_balance,
            "user": user_info,
        }), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/kyc/initiate", methods=["POST"])
def kyc_initiate():
    """Initiate KYC by validating PAN format & DB match and sending 6-digit email OTP."""
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    wallet_address = (body.get("wallet_address") or "").strip()
    pan_number = (body.get("pan_number") or "").strip().upper()

    if not wallet_address or not pan_number:
        return jsonify({"success": False, "error": "wallet_address and pan_number are required"}), 400
    if not PAN_REGEX.match(pan_number):
        return jsonify({"success": False, "error": "Invalid PAN format. Expected format like ABCDE1234F."}), 400

    try:
        db = _require_supabase()
        res_user = db.table("users").select("*").eq("wallet_address", wallet_address).execute()
        if res_user.data and res_user.data[0].get("verified", False):
            return jsonify({
                "success": True,
                "verified": True,
                "message": "User wallet is already verified",
            }), 200

        # Ensure PAN is not already linked to another wallet
        pan_owner = db.table("users").select("wallet_address").eq("pan_number", pan_number).execute()
        if pan_owner.data and pan_owner.data[0]["wallet_address"] != wallet_address:
            return jsonify({
                "success": False,
                "error": "This PAN number is already linked to another verified wallet.",
            }), 409

        res_pan = db.table("pan").select("*").eq("pan_number", pan_number).execute()
        if not res_pan.data:
            return jsonify({"success": False, "error": "PAN card not found in government records"}), 404

        pan_record = res_pan.data[0]
        email = pan_record.get("email")
        if not email:
            return jsonify({"success": False, "error": "No email address linked to this PAN record"}), 400

        otp_code = f"{random.randint(100000, 999999)}"
        expires_at = (_utc_now() + timedelta(minutes=OTP_EXPIRY_MINUTES)).isoformat()

        db.table("otp").insert({
            "phone_or_email": email,
            "otp_code": otp_code,
            "expires_at": expires_at,
            "is_used": False,
        }).execute()

        emailed = send_otp_email(email, otp_code)

        if not res_user.data:
            db.table("users").insert({
                "wallet_address": wallet_address,
                "full_name": pan_record.get("full_name"),
                "email": email,
                "verified": False,
            }).execute()
        else:
            db.table("users").update({
                "full_name": pan_record.get("full_name"),
                "email": email,
            }).eq("wallet_address", wallet_address).execute()

        return jsonify({
            "success": True,
            "verified": False,
            "email": email,
            "email_sent": emailed,
            "expires_in_minutes": OTP_EXPIRY_MINUTES,
            "message": "OTP verification code sent to registered email address",
        }), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/kyc/verify", methods=["POST"])
def kyc_verify():
    """Verify OTP and mark user wallet as KYC-verified."""
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    wallet_address = (body.get("wallet_address") or "").strip()
    pan_number = (body.get("pan_number") or "").strip().upper()
    otp_code = (body.get("otp_code") or "").strip()

    if not wallet_address or not pan_number or not otp_code:
        return jsonify({"success": False, "error": "wallet_address, pan_number, and otp_code are required"}), 400

    try:
        db = _require_supabase()

        pan_owner = db.table("users").select("wallet_address").eq("pan_number", pan_number).execute()
        if pan_owner.data and pan_owner.data[0]["wallet_address"] != wallet_address:
            return jsonify({
                "success": False,
                "error": "This PAN number is already linked to another wallet.",
            }), 409

        res_pan = db.table("pan").select("*").eq("pan_number", pan_number).execute()
        if not res_pan.data:
            return jsonify({"success": False, "error": "PAN record not found"}), 404

        pan_record = res_pan.data[0]
        email = pan_record.get("email")

        now_str = _utc_now().isoformat()
        res_otp = (
            db.table("otp")
            .select("*")
            .eq("phone_or_email", email)
            .eq("otp_code", otp_code)
            .eq("is_used", False)
            .gt("expires_at", now_str)
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        if not res_otp.data:
            return jsonify({"success": False, "error": "Invalid or expired OTP code"}), 400

        otp_record = res_otp.data[0]
        db.table("otp").update({"is_used": True}).eq("id", otp_record["id"]).execute()

        db.table("users").update({
            "verified": True,
            "pan_number": pan_number,
            "full_name": pan_record.get("full_name"),
            "email": email,
        }).eq("wallet_address", wallet_address).execute()

        return jsonify({
            "success": True,
            "verified": True,
            "message": "KYC Identity verification successful",
        }), 200
    except Exception as exc:
        if "unique" in str(exc).lower():
            return jsonify({"success": False, "error": "PAN number is already linked to another account."}), 409
        return jsonify({"success": False, "error": str(exc)}), 500


# ──────────────────────────────────────────────
#  OWNERSHIP VERIFICATION & AUDIT HISTORY
# ──────────────────────────────────────────────
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


@app.route("/api/property-history", methods=["GET"])
def get_property_history():
    """
    Fetch ownership transfer history by property name, flat_id, rtc_number, listing_id, or asset_id/token_id.
    """
    name = (request.args.get("name") or "").strip()
    flat_id = (request.args.get("flat_id") or "").strip()
    rtc_number = (request.args.get("rtc_number") or "").strip()
    listing_id = (request.args.get("listing_id") or "").strip()
    asset_id = (request.args.get("asset_id") or request.args.get("token_id") or "").strip()

    if not any([name, flat_id, rtc_number, listing_id, asset_id]):
        return jsonify({"success": False, "error": "Provide name, flat_id, rtc_number, listing_id, or asset_id"}), 400

    try:
        db = _require_supabase()
        if listing_id and not flat_id and not rtc_number:
            l_res = db.table("property_listings").select("flat_id, rtc_number").eq("id", listing_id).execute()
            if l_res.data:
                flat_id = l_res.data[0].get("flat_id") or ""
                rtc_number = l_res.data[0].get("rtc_number") or ""

        if asset_id and not flat_id and not rtc_number:
            try:
                tid = int(asset_id)
                a_res = db.table("apartment_records").select("flat_id").eq("token_id", tid).execute()
                if a_res.data:
                    flat_id = a_res.data[0]["flat_id"]
                else:
                    r_res = db.table("rtc_records").select("rtc_number").eq("token_id", tid).execute()
                    if r_res.data:
                        rtc_number = r_res.data[0]["rtc_number"]
            except ValueError:
                return jsonify({"success": False, "error": "asset_id must be an integer"}), 400

        query = db.table("property_ownership_history").select("*")
        if flat_id:
            query = query.eq("flat_id", flat_id)
        elif rtc_number:
            query = query.eq("rtc_number", rtc_number)
        elif name:
            query = query.ilike("property_name", f"%{name}%")
        else:
            return jsonify({"success": True, "data": []}), 200

        res = query.order("transfer_date", desc=True).execute()
        return jsonify({"success": True, "data": res.data or []}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/property-owner", methods=["GET"])
def get_property_owner():
    """
    Verify current legal owner and history of any property (flat or land) by:
      - query / asset_id (ASA token ID, RERA ID, RTC number, or Survey number)
      - optional type: 'flat' | 'land' | 'all'
    """
    raw_query = (
        request.args.get("query")
        or request.args.get("asset_id")
        or request.args.get("rera_id")
        or request.args.get("rtc_number")
        or request.args.get("survey_number")
        or ""
    ).strip()
    prop_type = (request.args.get("type") or "all").strip().lower()

    if not raw_query:
        return jsonify({"success": False, "error": "Search query (RERA ID, Survey/RTC No, or ASA ID) is required"}), 400

    try:
        db = _require_supabase()
        apt_record = None
        rtc_record = None
        rera_record = None

        is_int = raw_query.isdigit()

        if is_int:
            tid = int(raw_query)
            if prop_type in ("all", "flat"):
                a_res = db.table("apartment_records").select("*").eq("token_id", tid).execute()
                if a_res.data:
                    apt_record = a_res.data[0]
            if not apt_record and prop_type in ("all", "land"):
                r_res = db.table("rtc_records").select("*").eq("token_id", tid).execute()
                if r_res.data:
                    rtc_record = r_res.data[0]
        else:
            if prop_type in ("all", "flat"):
                # Try apartment_records by reraid, then rera_records
                a_res = db.table("apartment_records").select("*").eq("reraid", raw_query).limit(1).execute()
                if a_res.data:
                    apt_record = a_res.data[0]
                else:
                    rr_res = db.table("rera_records").select("*").eq("reraid", raw_query).execute()
                    if rr_res.data:
                        rera_record = rr_res.data[0]
            if not apt_record and not rera_record and prop_type in ("all", "land"):
                r_res = db.table("rtc_records").select("*").eq("rtc_number", raw_query).execute()
                if r_res.data:
                    rtc_record = r_res.data[0]
                else:
                    s_res = db.table("rtc_records").select("*").eq("survey_number", raw_query).execute()
                    if s_res.data:
                        rtc_record = s_res.data[0]

        if apt_record:
            flat_id = apt_record["flat_id"]
            token_id = apt_record.get("token_id")
            owner_wallet = apt_record.get("flat_owner_wallet")
            kyc_verified = False
            if owner_wallet:
                u_res = db.table("users").select("verified").eq("wallet_address", owner_wallet).execute()
                kyc_verified = bool(u_res.data and u_res.data[0].get("verified"))

            l_res = (
                db.table("property_listings")
                .select("id, status, price")
                .eq("flat_id", flat_id)
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            listing_info = l_res.data[0] if l_res.data else {}
            h_res = (
                db.table("property_ownership_history")
                .select("*")
                .eq("flat_id", flat_id)
                .order("transfer_date", desc=True)
                .execute()
            )

            return jsonify({
                "success": True,
                "data": {
                    "type": "flat",
                    "property_name": f"{apt_record['flatname']} - Flat {apt_record['flatno']}",
                    "owner_name": apt_record["flat_owner_name"],
                    "owner_pan_masked": _mask_pan(apt_record.get("flat_owner_pan")),
                    "owner_wallet": owner_wallet,
                    "kyc_verified": kyc_verified,
                    "rera_id": apt_record.get("reraid"),
                    "flatno": apt_record.get("flatno"),
                    "area": apt_record.get("area_sqft"),
                    "area_unit": "sqft",
                    "encumbrance_status": apt_record.get("encumbrance_status", "clear"),
                    "token_id": token_id,
                    "asset_id": token_id,
                    "ipfs_hash": apt_record.get("ipfs_hash") or "",
                    "status": listing_info.get("status") or "minted",
                    "listing_id": listing_info.get("id"),
                    "location": {
                        "locality": apt_record.get("location_village") or "",
                        "taluk": apt_record.get("location_taluk") or "",
                        "city": apt_record.get("location_district") or "",
                        "state": "Karnataka",
                        "pincode": "",
                    },
                    "history": h_res.data or [],
                },
            }), 200

        if rera_record:
            return jsonify({
                "success": True,
                "data": {
                    "type": "flat",
                    "property_name": rera_record.get("flat_name") or f"RERA Project {rera_record['reraid']}",
                    "owner_name": rera_record["builder_name"],
                    "owner_pan_masked": _mask_pan(rera_record.get("builder_pan")),
                    "owner_wallet": None,
                    "kyc_verified": False,
                    "rera_id": rera_record["reraid"],
                    "area": rera_record.get("area_sqft"),
                    "area_unit": "sqft",
                    "encumbrance_status": rera_record.get("encumbrance_status", "clear"),
                    "token_id": None,
                    "asset_id": None,
                    "ipfs_hash": "",
                    "status": "unminted",
                    "listing_id": None,
                    "location": {
                        "locality": rera_record.get("location_village") or "",
                        "taluk": rera_record.get("location_taluk") or "",
                        "city": rera_record.get("location_district") or "",
                        "state": "Karnataka",
                        "pincode": "",
                    },
                    "history": [],
                },
            }), 200

        if rtc_record:
            rtc_num = rtc_record["rtc_number"]
            token_id = rtc_record.get("token_id")
            owner_wallet = rtc_record.get("owner_wallet")
            kyc_verified = False
            if owner_wallet:
                u_res = db.table("users").select("verified").eq("wallet_address", owner_wallet).execute()
                kyc_verified = bool(u_res.data and u_res.data[0].get("verified"))

            l_res = (
                db.table("property_listings")
                .select("id, status, price")
                .eq("rtc_number", rtc_num)
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            listing_info = l_res.data[0] if l_res.data else {}
            h_res = (
                db.table("property_ownership_history")
                .select("*")
                .eq("rtc_number", rtc_num)
                .order("transfer_date", desc=True)
                .execute()
            )

            return jsonify({
                "success": True,
                "data": {
                    "type": "land",
                    "property_name": (
                        f"{rtc_record.get('land_type', 'Land')} Land — {rtc_record.get('location_village', '')}"
                    ),
                    "owner_name": rtc_record["owner_name"],
                    "owner_pan_masked": _mask_pan(rtc_record.get("owner_pan")),
                    "owner_wallet": owner_wallet,
                    "kyc_verified": kyc_verified,
                    "rtc_number": rtc_num,
                    "survey_no": rtc_record.get("survey_number") or rtc_num,
                    "land_type": rtc_record.get("land_type"),
                    "area": rtc_record.get("area_acres"),
                    "area_unit": "acres",
                    "encumbrance_status": rtc_record.get("encumbrance_status", "clear"),
                    "token_id": token_id,
                    "asset_id": token_id,
                    "ipfs_hash": rtc_record.get("ipfs_hash") or "",
                    "status": listing_info.get("status") or ("minted" if token_id else "unminted"),
                    "listing_id": listing_info.get("id"),
                    "location": {
                        "locality": rtc_record.get("location_village") or "",
                        "taluk": rtc_record.get("location_taluk") or "",
                        "hobli": rtc_record.get("location_hobli") or "",
                        "city": rtc_record.get("location_district") or "",
                        "state": "Karnataka",
                        "pincode": "",
                    },
                    "history": h_res.data or [],
                },
            }), 200

        return jsonify({"success": False, "error": "No matching property found in government or blockchain records"}), 404

    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


if __name__ == "__main__":
    app.run(debug=True, port=1000)
