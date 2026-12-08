import { Link } from 'react-router-dom'
import { MapPin, Maximize, Zap, CheckCircle, Building2, Landmark, AlertTriangle } from 'lucide-react'
import { formatPrice, getStatusBadge, STATUS_LABEL } from '../utils/api'
import './PropertyCard.css'

export default function PropertyCard({ property }) {
  const isFlat = property.type === 'flat'
  const statusLabel = STATUS_LABEL[property.status] || property.status

  return (
    <div className="property-card card card-hover">
      <div className="pc-image-wrapper">
        <div className="pc-image">
          {isFlat ? '🏢' : '🌾'}
        </div>
        <div className="pc-badges">
          <span className={`badge badge-${getStatusBadge(property.status)}`}>
            {statusLabel}
          </span>
          {property.kyc_verified && (
            <span className="badge badge-success kyc-badge" title="Owner KYC Verified">
              <CheckCircle size={10} /> Verified
            </span>
          )}
          {property.encumbrance_status && property.encumbrance_status !== 'clear' && (
            <span className="badge badge-warning kyc-badge" title={`Encumbrance: ${property.encumbrance_status}`}>
              <AlertTriangle size={10} /> {property.encumbrance_status}
            </span>
          )}
        </div>
        <div className="pc-type-tag">
          {isFlat ? <Building2 size={12} /> : <Landmark size={12} />}
          {isFlat ? 'Flat' : (property.land_type || 'Land')}
        </div>
      </div>

      <div className="card-body">
        <div className="pc-meta-top">
          <span className="pc-id-code">
            {isFlat
              ? `RERA: ${property.rera_id || 'Verified'}`
              : `Survey: ${property.survey_no || property.rtc_number || 'Verified'}`}
          </span>
          {property.token_id && (
            <span className="pc-token" title="Tokenized on Algorand">
              <Zap size={10} /> ASA {property.token_id}
            </span>
          )}
        </div>

        <h3 className="pc-title">{property.title}</h3>
        <div className="pc-location">
          <MapPin size={12} />
          {property.location.locality}, {property.location.city}
        </div>

        <div className="divider my-16" style={{ margin: '12px 0' }} />

        <div className="pc-specs">
          <div className="pc-spec">
            <Maximize size={14} />
            <span>{property.area} {property.area_unit}</span>
          </div>
          {isFlat && property.unit_no && (
            <div className="pc-spec">
              <span>🏠</span>
              <span>Unit {property.unit_no}</span>
            </div>
          )}
          {!isFlat && property.land_type && (
            <div className="pc-spec">
              <span>🌱</span>
              <span>{property.land_type}</span>
            </div>
          )}
        </div>

        <div className="divider my-16" style={{ margin: '12px 0' }} />

        <div className="pc-bottom">
          <div className="pc-price">{formatPrice(property.price)}</div>
          <Link to={`/properties/${property.id}`} className="btn btn-primary btn-sm">
            View Details
          </Link>
        </div>
      </div>
    </div>
  )
}
