import Foundation

/// The error codes the server returns in the `code` field of a failed response.
enum ServerError: String, CaseIterable, Error {
    case cardDeclined = "card_declined"
    case insufficientFunds = "insufficient_funds"
    case rateLimited = "rate_limited"
    case sessionExpired = "session_expired"
}
