export const API_BASE =
  import.meta.env.VITE_API_BASE_URL ??
  (import.meta.env.DEV ? '' : 'http://127.0.0.1:1000')

export async function apiFetch(path, options = {}) {
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`
  const isFormData = typeof FormData !== 'undefined' && options.body instanceof FormData
  const headers = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...(options.headers || {}),
  }
  const res = await fetch(url, { ...options, headers })
  const data = await res.json().catch(() => ({ success: false, error: `HTTP ${res.status}` }))
  return { ok: res.ok, status: res.status, data }
}

export const explorer = {
  asset: (id) => `https://testnet.explorer.perawallet.app/asset/${id}/`,
  address: (addr) => `https://testnet.explorer.perawallet.app/address/${addr}/`,
  tx: (txid) => `https://testnet.explorer.perawallet.app/tx/${txid}/`,
  ipfs: (cid) =>
    cid?.startsWith('http')
      ? cid
      : `https://gateway.pinata.cloud/ipfs/${(cid || '').replace(/^ipfs:\/\//, '').split('#')[0]}`,
}

export const formatPrice = (n) => {
  const num = Number(n) || 0
  return `${num.toLocaleString('en-IN', { maximumFractionDigits: 4 })} ALGO`
}

export const STATUS_LABEL = {
  listed: 'Listed',
  unlisted: 'Unlisted',
  escrow: 'In Escrow',
  sold: 'Sold',
  cancelled: 'Cancelled',
  pending: 'Pending',
  token_locked: 'Token Locked',
  payment_locked: 'Payment Locked',
  settled: 'Atomic Swap Settled',
  completely_settled: 'Fully Settled',
  minted: 'Tokenized',
  unminted: 'Not Tokenized',
}

export const getStatusBadge = (status) => {
  switch (status) {
    case 'listed':
    case 'completely_settled':
    case 'settled':
    case 'accepted':
      return 'success'
    case 'escrow':
    case 'token_locked':
    case 'payment_locked':
    case 'pending':
      return 'warning'
    case 'cancelled':
    case 'rejected':
      return 'error'
    case 'sold':
    case 'unlisted':
    default:
      return 'gray'
  }
}

export function mapListingToProperty(listing) {
  const rera = listing.rera_records || {}
  const apt = listing.apartment_records || {}
  const rtc = listing.rtc_records || {}

  const isLand =
    listing.property_type === 'land' ||
    (Boolean(listing.rtc_number || rtc.rtc_number) && !apt.flat_id)
  const isFlat = !isLand

  const title =
    listing.property_name ||
    (isFlat && apt.flatname
      ? `${apt.flatname} - Flat ${apt.flatno}`
      : isLand && rtc.rtc_number
        ? `${rtc.land_type || 'Land'} Land — ${rtc.location_village || 'Unknown'} (${rtc.survey_number || rtc.rtc_number})`
        : `${isFlat ? 'Flat' : 'Land'} in ${rera.location_village || rtc.location_village || 'Unknown'}`)

  const locality = apt.location_village || rtc.location_village || rera.location_village || 'Unknown'
  const city = apt.location_district || rtc.location_district || rera.location_district || 'Unknown'
  const taluk = apt.location_taluk || rtc.location_taluk || rera.location_taluk || ''
  const hobli = rtc.location_hobli || ''
  const encumbrance = apt.encumbrance_status || rtc.encumbrance_status || rera.encumbrance_status || 'clear'

  const description = isFlat
    ? `${apt.flatname || 'RERA verified'} apartment unit${apt.flatno ? ` (Flat ${apt.flatno})` : ''} located in ${locality}${taluk ? `, ${taluk}` : ''}, ${city}. Encumbrance status: ${encumbrance.toUpperCase()}.`
    : `${rtc.land_type || 'Verified'} land parcel in ${locality}${hobli ? `, ${hobli} Hobli` : ''}${taluk ? `, ${taluk}` : ''}, ${city}. Survey No: ${rtc.survey_number || rtc.rtc_number || 'N/A'}. Encumbrance status: ${encumbrance.toUpperCase()}.`

  const tokenId = listing.token_id ?? listing.asset_id ?? apt.token_id ?? rtc.token_id ?? null
  const ipfsCid = listing.ipfs_hash || apt.ipfs_hash || rtc.ipfs_hash || ''
  const rawDocUrl = apt.raw_doc_url || rtc.raw_doc_url || rera.raw_doc_url || ''

  const amenities = ['Govt. Verified', `${encumbrance === 'clear' ? 'Clear Title' : `Title: ${encumbrance}`}`, 'Atomic Escrow Ready']
  if (isLand && rtc.land_type) amenities.push(rtc.land_type)
  if (tokenId) amenities.push(`Algorand ASA #${tokenId}`)

  return {
    id: listing.id,
    type: isFlat ? 'flat' : 'land',
    title,
    description,
    location: {
      locality,
      taluk,
      hobli,
      city,
      state: 'Karnataka',
      pincode: '',
    },
    price: Number(listing.price) || 0,
    area: isFlat ? Number(apt.area_sqft || rera.area_sqft || 0) : Number(rtc.area_acres || 0),
    area_unit: isFlat ? 'sqft' : 'acres',
    rera_id: listing.rera_id || apt.reraid || rera.reraid || '',
    unit_no: apt.flatno || '',
    rtc_number: listing.rtc_number || rtc.rtc_number || '',
    survey_no: rtc.survey_number || rtc.rtc_number || '',
    land_type: rtc.land_type || '',
    encumbrance_status: encumbrance,
    token_id: tokenId,
    asset_id: tokenId,
    ipfs_cid: ipfsCid,
    raw_doc_url: rawDocUrl,
    status: listing.status || 'listed',
    expiry_days: listing.expiry_days || 7,
    owner_wallet: listing.seller_wallet,
    owner_name: apt.flat_owner_name || rtc.owner_name || rera.builder_name || 'Verified Owner',
    kyc_verified: listing.owner_kyc_verified ?? true,
    amenities,
    ownership_history: listing.ownership_history || [],
    created_at: listing.created_at,
  }
}

export function decodeBase64ToUint8Array(b64Str) {
  const binaryString = window.atob(b64Str)
  const bytes = new Uint8Array(binaryString.length)
  for (let i = 0; i < binaryString.length; i++) {
    bytes[i] = binaryString.charCodeAt(i)
  }
  return bytes
}

export function uint8ArrayToBase64(bytes) {
  let binary = ''
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i])
  }
  return window.btoa(binary)
}
