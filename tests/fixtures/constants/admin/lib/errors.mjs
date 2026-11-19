/* The errors the server names. */
export const BUDGET_CLOSED = "BUDGET_CLOSED" // closed budget
export const CONFLICT = "CONFLICT"
export const DUPLICATE_NAME = "duplicate name"
export const RECEIPT_INVALID = "RECEIPT_INVALID"
export const RATE_LIMITED = "RATE_LIMITED"
export const PREMIUM_REQUIRED = "PREMIUM_REQUIRED"
export const QUOTA_REACHED = "QUOTA_REACHED"
export const CURRENCY_LOCKED = "CURRENCY_LOCKED"
export const UPDATE_REQUIRED = "UPDATE_REQUIRED"
export const NOT_FOUND = "NOT_FOUND"
export const isCode = (value) => /^[A-Z_]+$|"/.test(value)
