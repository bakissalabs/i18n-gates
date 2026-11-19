// Package apperr names the errors the API returns.
package apperr

// Code is a stable error name; clients match on it.
type Code string

// REMOVED_CODE was retired in 2025: a comment that cites a value declares nothing.
const (
	BudgetClosed  Code = "BUDGET_CLOSED" // the budget of the month is closed
	Conflict      Code = "CONFLICT"
	DuplicateName Code = "duplicate name"
	RateLimited   Code = "RATE_LIMITED"
	Premium       Code = "PREMIUM_REQUIRED"
	CurrencyLock  Code = "CURRENCY_LOCKED"
	Internal      Code = "INTERNAL"
)

/* const Removed = "REMOVED_CODE" */
