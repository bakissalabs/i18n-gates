// Package apperr names the errors the API returns to its clients.
package apperr

// Code is a stable error name; clients match on it.
type Code string

const (
	CardDeclined      Code = "card_declined"
	InsufficientFunds Code = "insufficient_funds"
	RateLimited       Code = "rate_limited"
	SessionExpired    Code = "session_expired"
)
