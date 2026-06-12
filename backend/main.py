"""
main.py  –  Flask REST API for Tock-it tokenisation
───────────────────────────────────────────────────
POST /api/tokenise
  Body (JSON):
    {
      "rera_id":          "PRM/KA/RERA/...",
      "seller_mnemonic":  "word1 word2 ... word25"
    }

  Returns:
    {
      "success": true,
      "data": {
        "rera_id": "...",
        "seller_wallet": "ALGO...",
        "ipfs_hash": "Qm...",
        "ipfs_url": "https://gateway.pinata.cloud/ipfs/Qm...",
        "no_of_flats": 15,
        "assets": [
          {"asset_id": 123456, "flat_index": 1},
          ...
        ]
      }
    }
"""

from flask import Flask, request, jsonify # Correct
from flask_cors import CORS
import os
from dotenv import load_dotenv

# Load .env BEFORE any module that reads os.environ
basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(basedir, '.env'))

from rera_token_create import initiate_tokenise, complete_tokenise, fetch_rera_record, supabase  # noqa: E402

app = Flask(__name__)
CORS(app)


@app.route("/api/verify", methods=["POST"])
def verify():
    """
    Verify a RERA ID exists and the user owns it.
    Expects JSON body with:
      - rera_id (str)
      - seller_wallet (str)
    """
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    rera_id = body.get("rera_id", "").strip()
    seller_wallet = body.get("seller_wallet", "").strip()
    if not rera_id:
        return jsonify({"success": False, "error": "rera_id is required"}), 400

    try:
        record = fetch_rera_record(rera_id)

        # Ownership check if wallet provided
        if seller_wallet:
            # Check if already minted
            if record.get("is_token_generated"):
                print(f"[VERIFY] REJECTED: Tokens already minted for {rera_id}")
                return jsonify({"success": False, "error": "Tokens have already been minted for this RERA ID."}), 400

            # Fetch user's PAN
            user_res = supabase.table("users").select("pan_number").eq("wallet_address", seller_wallet).execute()
            if not user_res.data or not user_res.data[0].get("pan_number"):
                print(f"[VERIFY] REJECTED: No PAN linked to wallet {seller_wallet}")
                return jsonify({"success": False, "error": "Your account has no PAN linked. Complete KYC first."}), 403

            user_pan = user_res.data[0]["pan_number"].strip().upper()
            builder_pan = record.get("builder_pan", "").strip().upper()

            print(f"\n" + "="*50)
            print(f"[VERIFY] Ownership Check for RERA: {rera_id}")
            print(f"[VERIFY] User Wallet: {seller_wallet}")
            print(f"[VERIFY] User PAN (from users table): {user_pan}")
            print(f"[VERIFY] Builder PAN (from rera_records): {builder_pan}")
            print(f"[VERIFY] Match: {user_pan == builder_pan}")
            print("="*50 + "\n")

            if user_pan != builder_pan:
                return jsonify({"success": False, "error": "This property does not belong to you. Your PAN does not match the builder PAN on record."}), 403

        return jsonify({"success": True, "data": record}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/tokenise", methods=["POST"])
def tokenise():
    """
    Tokenise a RERA-registered property - Initiation step.

    Expects JSON body with:
      - rera_id          (str)  – RERA registration string
      - seller_wallet    (str)  – The public address of the seller's wallet
      - price            (str)
    """
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    rera_id = body.get("rera_id", "").strip()
    seller_wallet = body.get("seller_wallet", "").strip()
    price_str = body.get("price", "0")
    
    try:
        price = float(price_str)
    except ValueError:
        price = 0.0

    # ── validation ──────────────────────────────
    if not rera_id:
        return jsonify({"success": False, "error": "rera_id is required"}), 400
    if not seller_wallet:
        return jsonify({"success": False, "error": "seller_wallet is required"}), 400

    try:
        # Ownership check: user's PAN must match builder_pan in rera_records
        user_res = supabase.table("users").select("pan_number").eq("wallet_address", seller_wallet).execute()
        if not user_res.data or not user_res.data[0].get("pan_number"):
            return jsonify({"success": False, "error": "Your account has no PAN linked. Complete KYC first."}), 403

        rera_res = supabase.table("rera_records").select("builder_pan, is_token_generated").eq("reraid", rera_id).execute()
        if not rera_res.data:
            return jsonify({"success": False, "error": "RERA ID not found in database."}), 404

        if rera_res.data[0].get("is_token_generated"):
            return jsonify({"success": False, "error": "Tokens have already been minted for this RERA ID."}), 400

        user_pan = user_res.data[0]["pan_number"].strip().upper()
        builder_pan = rera_res.data[0]["builder_pan"].strip().upper()
        if user_pan != builder_pan:
            return jsonify({"success": False, "error": "This property does not belong to you. Your PAN does not match the builder PAN on record."}), 403

        result = initiate_tokenise(rera_id, seller_wallet, price)
        return jsonify({"success": True, "data": result}), 201
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 404
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/tokenise-complete", methods=["POST"])
def tokenise_complete():
    """
    Completes the tokenisation process by submitting signed opt-in txns.

    Expects JSON body with:
      - seller_wallet (str)
      - signed_txns (list of base64 strings)
      - asset_ids (list of int)
      - rera_id (str)
      - price (float)
      - expiry_days (int)
    """
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400

    seller_wallet = body.get("seller_wallet", "").strip()
    signed_txns = body.get("signed_txns", [])
    asset_ids = body.get("asset_ids", [])
    rera_id = body.get("rera_id", "").strip()
    price = float(body.get("price", 0))
    expiry_days = int(body.get("expiry_days", 7))

    if not seller_wallet or not signed_txns or not asset_ids:
        return jsonify({"success": False, "error": "Missing required fields"}), 400

    try:
        result = complete_tokenise(seller_wallet, signed_txns, asset_ids, rera_id, price, expiry_days)
        return jsonify({"success": True, "data": result}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500


@app.route("/api/listings", methods=["GET"])
def get_listings():
    """
    Fetch all available property listings.
    Joins property_listings with rera_records.
    """
    try:
        # Supabase allows joining via foreign keys
        response = supabase.table("property_listings").select("*, rera_records(*), apartment_records(*)").eq("status", "listed").execute()
        return jsonify({"success": True, "data": response.data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/seller-properties/<wallet>", methods=["GET"])
def get_seller_properties(wallet: str):
    """Fetch all properties for a specific seller, including unlisted ones."""
    try:
        response = supabase.table("property_listings").select("*, rera_records(*), apartment_records(*)").eq("seller_wallet", wallet).execute()
        return jsonify({"success": True, "data": response.data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/list-property", methods=["POST"])
def list_property():
    """Update a specific unlisted property to listed."""
    body = request.get_json(force=True, silent=True)
    property_id = body.get("property_id")
    if not property_id:
        return jsonify({"success": False, "error": "Missing property_id"}), 400
    try:
        response = supabase.table("property_listings").update({"status": "listed"}).eq("id", property_id).execute()
        return jsonify({"success": True, "data": response.data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

# ── Escrow System ──────────────────────────────
from escrow_service import (
    create_escrow_contract, get_escrow_details, update_escrow_status,
    simulate_lock_token, simulate_lock_payment,
    build_lock_token_txn_b64, build_lock_payment_txn_b64, submit_signed_lock, settle_offchain, expire_escrow
)

@app.route("/api/buy-request", methods=["POST"])
def create_buy_request():
    body = request.get_json(force=True, silent=True)
    if not body: return jsonify({"success": False, "error": "Request body must be JSON"}), 400
    try:
        # First, fetch the listing details
        listing = supabase.table("property_listings").select("*, rera_records(*), apartment_records(*)").eq("id", body["listing_id"]).single().execute()
        if not listing.data:
            return jsonify({"success": False, "error": "Listing not found"}), 404
            
        apt = listing.data.get("apartment_records")
        if apt:
            property_title = f"{apt.get('flatname', 'Flat')} - Flat {apt.get('flatno', '')}"
        else:
            property_title = f"Land in {listing.data.get('rera_records', {}).get('location_village', 'Unknown')}"
        
        req = supabase.table("buy_requests").insert({
            "listing_id": body["listing_id"],
            "property_title": property_title,
            "buyer_wallet": body["buyer_wallet"],
            "buyer_name": body.get("buyer_name", "Anonymous"),
            "amount": body["amount"]
        }).execute()
        return jsonify({"success": True, "data": req.data}), 201
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/seller-requests/<wallet>", methods=["GET"])
def get_seller_requests(wallet: str):
    try:
        # Get listings owned by this seller
        listings = supabase.table("property_listings").select("id").eq("seller_wallet", wallet).execute()
        listing_ids = [l["id"] for l in listings.data]
        if not listing_ids:
            return jsonify({"success": True, "data": []}), 200
            
        reqs = supabase.table("buy_requests").select("*, property_listings(*, rera_records(*), apartment_records(*))").in_("listing_id", listing_ids).execute()
        
        data = []
        for r in reqs.data:
            listing = r.get("property_listings", {})
            if listing:
                apt = listing.get("apartment_records")
                if apt:
                    r["property_title"] = f"{apt.get('flatname', 'Flat')} - Flat {apt.get('flatno', '')}"
                else:
                    r["property_title"] = f"Land in {listing.get('rera_records', {}).get('location_village', 'Unknown')}"
            data.append(r)
            
        return jsonify({"success": True, "data": data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/buyer-requests/<wallet>", methods=["GET"])
def get_buyer_requests(wallet: str):
    try:
        reqs = supabase.table("buy_requests").select("*, property_listings(*, rera_records(*), apartment_records(*))").eq("buyer_wallet", wallet).execute()
        
        data = []
        for r in reqs.data:
            listing = r.get("property_listings", {})
            if listing:
                apt = listing.get("apartment_records")
                if apt:
                    r["property_title"] = f"{apt.get('flatname', 'Flat')} - Flat {apt.get('flatno', '')}"
                else:
                    r["property_title"] = f"Land in {listing.get('rera_records', {}).get('location_village', 'Unknown')}"
            data.append(r)
            
        return jsonify({"success": True, "data": data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/decline-deal", methods=["POST"])
def decline_deal():
    """Seller declines/rejects the deal request."""
    body = request.get_json(force=True, silent=True)
    req_id = body.get("request_id")
    try:
        supabase.table("buy_requests").update({"status": "rejected"}).eq("id", req_id).execute()
        return jsonify({"success": True}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/accept-deal", methods=["POST"])
def accept_deal():
    """Seller accepts the deal. We transition the request to accepted and create Escrow."""
    body = request.get_json(force=True, silent=True)
    req_id = body.get("request_id")
    try:
        # 1. Update request status
        supabase.table("buy_requests").update({"status": "accepted"}).eq("id", req_id).execute()
        buy_req = supabase.table("buy_requests").select("*").eq("id", req_id).single().execute().data
        
        listing_id = buy_req["listing_id"]
        listing = supabase.table("property_listings").select("*").eq("id", listing_id).single().execute().data
        expiry_days = listing.get("expiry_days", 7)
        
        # 2. Update listing status
        supabase.table("property_listings").update({"status": "escrow"}).eq("id", listing_id).execute()
        
        # 3. Create Escrow LogicSig Contract (funds + opt-in to ASA intrinsically)
        wallet_info = create_escrow_contract(
            buyer_addr=buy_req["buyer_wallet"],
            seller_addr=listing["seller_wallet"],
            asset_id=int(listing["token_id"]),
            amount_algo=float(buy_req["amount"])
        )
        
        esc = supabase.table("escrows").insert({
            "buy_request_id": req_id,
            "property_id": listing_id,
            "property_title": buy_req["property_title"],
            "asset_id": listing["token_id"],
            "escrow_address": wallet_info["address"],
            "seller_wallet": listing["seller_wallet"],
            "buyer_wallet": buy_req["buyer_wallet"],
            "amount": buy_req["amount"],
            "expiry_days": expiry_days
        }).execute()
        
        return jsonify({"success": True, "data": esc.data}), 201
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/escrows/<wallet>", methods=["GET"])
def get_escrows(wallet: str):
    """Returns all escrows where wallet is buyer or seller."""
    try:
        escrows = supabase.table("escrows").select("*, property_listings(*, rera_records(*), apartment_records(*))").or_(f"seller_wallet.eq.{wallet},buyer_wallet.eq.{wallet}").execute()
        # hide mnemonic
        data = []
        for e in escrows.data:
            e.pop("escrow_mnemonic", None)
            listing = e.get("property_listings", {})
            if listing:
                apt = listing.get("apartment_records")
                if apt:
                    e["property_title"] = f"{apt.get('flatname', 'Flat')} - Flat {apt.get('flatno', '')}"
                else:
                    e["property_title"] = f"Land in {listing.get('rera_records', {}).get('location_village', 'Unknown')}"
            data.append(e)
            
        return jsonify({"success": True, "data": data}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/escrow/detail/<id>", methods=["GET"])
def get_escrow_detail(id: str):
    try:
        escrow = get_escrow_details(id)
        # Scrub mnemonic before returning to frontend!
        escrow.pop("escrow_mnemonic", None)
        return jsonify({"success": True, "data": escrow}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/escrow/build-lock-token-tx/<id>", methods=["GET"])
def build_lock_token_tx(id: str):
    """Builds an unsigned ASA transfer transaction for the Seller's Pera wallet"""
    try:
        b64_msgpack = build_lock_token_txn_b64(id)
        return jsonify({"success": True, "data": b64_msgpack}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/escrow/build-lock-payment-tx/<id>", methods=["GET"])
def build_lock_payment_tx(id: str):
    try:
        b64_msgpack = build_lock_payment_txn_b64(id)
        return jsonify({"success": True, "data": b64_msgpack}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/escrow/submit-signed-lock", methods=["POST"])
def submit_signed_lock_route():
    body = request.get_json(force=True, silent=True)
    escrow_id = body.get("escrow_id")
    signed_b64 = body.get("signed_b64")
    lock_type = body.get("lock_type") # "token" or "payment"
    
    if not escrow_id or not signed_b64 or not lock_type:
        return jsonify({"success": False, "error": "Missing fields"}), 400
        
    try:
        submit_signed_lock(escrow_id, signed_b64, lock_type)
        return jsonify({"success": True}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/escrow/settle-offchain", methods=["POST"])
def finalize_settle_offchain():
    """Manual unfreeze endpoint to finalize property transfer offchain."""
    body = request.get_json(force=True, silent=True)
    escrow_id = body.get("escrow_id")
    if not escrow_id:
        return jsonify({"success": False, "error": "escrow_id is required"}), 400
    try:
        settle_offchain(escrow_id)
        return jsonify({"success": True}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/escrow/expire", methods=["POST"])
def expire_escrow_route():
    body = request.get_json(force=True, silent=True)
    escrow_id = body.get("escrow_id")
    try:
        expire_escrow(escrow_id)
        return jsonify({"success": True}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

@app.route("/api/escrow/upload-utr", methods=["POST"])
def upload_utr_route():
    body = request.get_json(force=True, silent=True)
    escrow_id = body.get("escrow_id")
    utr_number = body.get("utr_number")
    if not escrow_id or not utr_number:
        return jsonify({"success": False, "error": "Missing fields"}), 400
    try:
        from datetime import datetime
        supabase.table("escrows").update({"utr_number": utr_number, "utr_uploaded_at": datetime.utcnow().isoformat()}).eq("id", escrow_id).execute()
        return jsonify({"success": True}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 500

# ── KYC / Authentication Layer ────────────────────────
import random
from datetime import datetime, timedelta
import smtplib
from email.mime.text import MIMEText

def send_otp_email(to_email: str, otp_code: str):
    """Send OTP via SMTP if configured, otherwise print to console."""
    smtp_server = os.getenv("SMTP_SERVER")
    smtp_port = os.getenv("SMTP_PORT", "587")
    smtp_user = os.getenv("SMTP_USER")
    smtp_password = os.getenv("SMTP_PASSWORD")
    sender_email = os.getenv("SMTP_SENDER", smtp_user or "noreply@dland.com")

    subject = f"Tock-it KYC OTP Verification Code: {otp_code}"
    body = f"""Hello,

Your 6-digit OTP verification code for Tock-it Real Estate KYC is: {otp_code}

This code will expire in 10 minutes. Do not share this OTP with anyone.

Best regards,
Tock-it Team"""

    print(f"\n" + "="*50)
    print(f"[OTP SYSTEM] Attempting to send OTP: {otp_code}")
    print(f"[OTP SYSTEM] From: {sender_email}")
    print(f"[OTP SYSTEM] To: {to_email}")
    print("="*50 + "\n")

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
            print(f"[KYC] OTP {otp_code} successfully emailed to {to_email}")
            return True
        except Exception as e:
            print(f"[KYC] Failed to send email via SMTP: {e}")
            
    # Fallback to printing to console
    print(f"\n" + "="*50)
    print(f"[MOCK EMAIL] To: {to_email}")
    print(f"[MOCK EMAIL] Subject: {subject}")
    print(f"[MOCK EMAIL] OTP CODE: {otp_code}")
    print("="*50 + "\n")
    return False

@app.route("/api/user/status/<wallet>", methods=["GET"])
def get_user_status(wallet: str):
    """Check if the wallet address is registered and verified. Auto-insert if new."""
    try:
        res = supabase.table("users").select("*").eq("wallet_address", wallet).execute()
        if not res.data:
            supabase.table("users").insert({
                "wallet_address": wallet,
                "full_name": "Anonymous User",
                "verified": False
            }).execute()
            return jsonify({
                "success": True, 
                "verified": False, 
                "registered": True,
                "user": {"wallet_address": wallet, "verified": False}
            }), 200
        
        user_info = res.data[0]
        return jsonify({
            "success": True,
            "verified": user_info.get("verified", False),
            "registered": True,
            "user": user_info
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/kyc/initiate", methods=["POST"])
def kyc_initiate():
    """Initiates KYC by validating PAN and sending OTP."""
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400
        
    wallet_address = body.get("wallet_address", "").strip()
    pan_number = body.get("pan_number", "").strip().upper()
    
    if not wallet_address or not pan_number:
        return jsonify({"success": False, "error": "wallet_address and pan_number are required"}), 400
        
    try:
        # Check if user is already verified
        res_user = supabase.table("users").select("*").eq("wallet_address", wallet_address).execute()
        if res_user.data and res_user.data[0].get("verified", False):
            return jsonify({
                "success": True,
                "verified": True,
                "message": "User wallet is already verified"
            }), 200
            
        # Check if PAN exists in database
        res_pan = supabase.table("pan").select("*").eq("pan_number", pan_number).execute()
        if not res_pan.data:
            return jsonify({
                "success": False, 
                "error": "PAN card not found in government records"
            }), 404
            
        pan_record = res_pan.data[0]
        email = pan_record.get("email")
        
        if not email:
            return jsonify({
                "success": False,
                "error": "No email address linked to this PAN record"
            }), 400
            
        # Generate 6-digit OTP
        otp_code = f"{random.randint(100000, 999999)}"
        expires_at = (datetime.utcnow() + timedelta(minutes=5)).isoformat()
        
        # Save OTP to database
        supabase.table("otp").insert({
            "phone_or_email": email,
            "otp_code": otp_code,
            "expires_at": expires_at,
            "is_used": False
        }).execute()
        
        # Send OTP
        send_otp_email(email, otp_code)
        
        # Ensure user record exists (not verified yet)
        if not res_user.data:
            supabase.table("users").insert({
                "wallet_address": wallet_address,
                "full_name": pan_record.get("full_name"),
                "email": email,
                "verified": False
            }).execute()
        else:
            supabase.table("users").update({
                "full_name": pan_record.get("full_name"),
                "email": email
            }).eq("wallet_address", wallet_address).execute()
            
        return jsonify({
            "success": True,
            "verified": False,
            "email": email,
            "message": "OTP verification code sent to registered email address"
        }), 200
        
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/kyc/verify", methods=["POST"])
def kyc_verify():
    """Verifies OTP and marks user as verified."""
    body = request.get_json(force=True, silent=True)
    if not body:
        return jsonify({"success": False, "error": "Request body must be JSON"}), 400
        
    wallet_address = body.get("wallet_address", "").strip()
    pan_number = body.get("pan_number", "").strip().upper()
    otp_code = body.get("otp_code", "").strip()
    
    if not wallet_address or not pan_number or not otp_code:
        return jsonify({"success": False, "error": "wallet_address, pan_number, and otp_code are required"}), 400
        
    try:
        # Get PAN record for email lookup
        res_pan = supabase.table("pan").select("*").eq("pan_number", pan_number).execute()
        if not res_pan.data:
            return jsonify({"success": False, "error": "PAN record not found"}), 404
            
        pan_record = res_pan.data[0]
        email = pan_record.get("email")
        
        # Fetch matching, unused OTP code for this email that has not expired
        now_str = datetime.utcnow().isoformat()
        res_otp = supabase.table("otp").select("*")\
            .eq("phone_or_email", email)\
            .eq("otp_code", otp_code)\
            .eq("is_used", False)\
            .gt("expires_at", now_str)\
            .order("created_at", desc=True)\
            .limit(1)\
            .execute()
            
        if not res_otp.data:
            return jsonify({"success": False, "error": "Invalid or expired OTP code"}), 400
            
        otp_record = res_otp.data[0]
        
        # Mark OTP as used
        supabase.table("otp").update({"is_used": True}).eq("id", otp_record["id"]).execute()
        
        # Update user as verified and link PAN
        supabase.table("users").update({
            "verified": True,
            "pan_number": pan_number,
            "full_name": pan_record.get("full_name")
        }).eq("wallet_address", wallet_address).execute()
        
        return jsonify({
            "success": True,
            "verified": True,
            "message": "KYC Identity verification successful"
        }), 200
        
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# ── health check ──────────────────────────────
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


@app.route("/api/property-history", methods=["GET"])
def get_property_history():
    """
    Search ownership history by property name.
    Query param 'name' performs case-insensitive substring match on property_name.
    Returns records ordered from most recent to oldest.
    """
    name = request.args.get("name", "").strip()
    if not name:
        return jsonify({"success": False, "error": "property name required"}), 400
    try:
        res = supabase.table("property_ownership_history")\
            .select("*")\
            .ilike("property_name", f"%{name}%")\
            .order("transfer_date", desc=True)\
            .execute()
        return jsonify({"success": True, "data": res.data}), 200
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


    app.run(debug=True, port=1000)
@app.route("/api/property-owner", methods=["GET"])
def get_property_owner():
    """Get the current owner of a property using asset_id."""
    asset_id = request.args.get("asset_id", "").strip()
    print(f"[LOG] Received asset_id: {asset_id}")
    if not asset_id:
        return jsonify({"success": False, "error": "asset_id required"}), 400

    try:
        asset_id_int = int(asset_id)
    except ValueError:
        print("[LOG] asset_id not integer")
        return jsonify({"success": False, "error": "asset_id must be an integer"}), 400
    print(f"[LOG] asset_id_int: {asset_id_int}")

    try:
        listing_res = (
            supabase.table("property_listings")
            .select("flat_id")
            .eq("token_id", asset_id_int)
            .execute()
        )

        if not listing_res.data:
            return jsonify({"success": False, "error": "No property found for this asset_id"}), 404

        flat_id = listing_res.data[0]["flat_id"]

        owner_res = (
            supabase.table("apartment_records")
            .select("flatname, flatno, flat_owner_name, flat_owner_pan, flat_owner_wallet")
            .eq("flat_id", flat_id)
            .execute()
        )

        if not owner_res.data:
            return jsonify({"success": False, "error": "Apartment record not found"}), 404

        owner = owner_res.data[0]

        return jsonify({
            "success": True,
            "data": {
                "asset_id": asset_id_int,
                "property_name": f"{owner['flatname']} - Flat {owner['flatno']}",
                "owner_name": owner["flat_owner_name"],
                "owner_pan": owner["flat_owner_pan"],
                "owner_wallet": owner["flat_owner_wallet"]
            }
        }), 200

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
if __name__ == "__main__":
    app.run(debug=True, port=1000)
