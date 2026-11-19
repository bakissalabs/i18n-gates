/// The errors the server names.
abstract final class ServerError {
  static const budgetClosed = 'BUDGET_CLOSED'; // closed budget
  static const conflict = 'CONFLICT';
  static const String duplicateName = 'duplicate name';
  static const receiptInvalid = 'RECEIPT_INVALID';
  static const rateLimited = "RATE_LIMITED";
  static const premiumRequired = 'PREMIUM_REQUIRED';
  static const quotaReached = 'QUOTA_REACHED';
  static const readOnly = 'READ_ONLY';
  static const updateRequired = 'UPDATE_REQUIRED';
  static const unknown = 'UNKNOWN';
  // static const removed = 'REMOVED_CODE';
}
