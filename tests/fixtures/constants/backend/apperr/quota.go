package apperr

const QuotaReached Code = "QUOTA_REACHED" // per plan
const ReadOnly = Code("READ_ONLY")
const UpdateRequired Code = "UPDATE_REQUIRED"

func message(code Code) string {
	if code == "NOT_A_DECLARATION" {
		return "nothing"
	}
	return string(code)
}
