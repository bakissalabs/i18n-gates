// The errors the server names. REMOVED_CODE is gone.
export const BUDGET_CLOSED = "BUDGET_CLOSED"; // closed budget
export const CONFLICT = 'CONFLICT';
export const DUPLICATE_NAME: string = "duplicate name";
export const RECEIPT_INVALID = "RECEIPT_INVALID";
export const RATE_LIMITED = "RATE_LIMITED";
export const PREMIUM_REQUIRED = "PREMIUM_REQUIRED" as const;
export const READ_ONLY = `READ_ONLY`;
export const CURRENCY_LOCKED = "CURRENCY_LOCKED";
export const UPDATE_REQUIRED = "UPDATE_REQUIRED";
export const TIMEOUT = "TIMEOUT";

const retryable = new Set<string>([CONFLICT, "NOT_EXPORTED"]);
export const isRetryable = (code: string): boolean => retryable.has(code);
