import Foundation

/// The errors the server names. `REMOVED_CODE` is gone; the comment declares nothing.
enum ServerError: String, CaseIterable, Error {
    case budgetClosed = "BUDGET_CLOSED" // closed budget
    case conflict = "CONFLICT"
    case duplicateName = "duplicate name"
    case receiptInvalid = "RECEIPT_INVALID"
    case premiumRequired = "PREMIUM_REQUIRED", quotaReached = "QUOTA_REACHED"
    case readOnly = "READ_ONLY"
    case currencyLocked = "CURRENCY_LOCKED"
    case UPDATE_REQUIRED
    case CANCELLED

    var isRetryable: Bool {
        switch self {
        case .conflict: return true
        default: return false
        }
    }
}
